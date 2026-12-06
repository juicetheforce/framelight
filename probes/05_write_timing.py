"""Frame send cost: ten separate writes vs one padded write.

On one awake module, repeatedly draws the same static dim gradient (no
visible change) and measures:
  * host time spent inside write() for one frame (what blocks a sender);
  * device-confirmed time: frame + Version query until the 32-byte reply
    arrives, minus the bare query round trip (what the device needs);
  * sustained throughput: 40 frames back to back, then one query.
Modes: 'separate' = 9 StageCol + Flush as 10 writes (upstream app's way);
'padded' = the same 10 commands each zero-padded to 64 bytes, one write.
(Unpadded concatenation is not tested: 04_framing shows it drops commands.)
"""
import json, os, statistics as st, sys, time
sys.path.insert(0, os.path.dirname(__file__))
from _matrix import SafeMatrices, frame_packets, gradient, query, short, CMD_VERSION

def payload(mode, px):
    pk = frame_packets(px)
    return pk if mode == "separate" else [b"".join(p.ljust(64, b"\0") for p in pk)]

def pct(xs, q):
    xs = sorted(xs); return xs[min(len(xs) - 1, int(q * len(xs)))]

target = sys.argv[1] if len(sys.argv) > 1 else "3.3"
out = {"port": target}
with SafeMatrices() as m:
    path, s = next((p, s) for p, s in m.ports.items() if short(p).startswith(f"0:{target}:"))
    s.timeout = 8.0; query(s, CMD_VERSION); s.timeout = 1.0  # wake first
    px = gradient(peak=60)
    rtt = []
    for _ in range(30):
        t0 = time.perf_counter(); r = query(s, CMD_VERSION); rtt.append((time.perf_counter() - t0) * 1e3)
    out["bare_query_rtt_ms"] = {"median": round(st.median(rtt), 2), "p95": round(pct(rtt, .95), 2)}
    print(json.dumps(out), flush=True)
    for mode in ("separate", "padded"):
        chunks = payload(mode, px)
        wr, conf = [], []
        for _ in range(30):
            s.reset_input_buffer()
            t0 = time.perf_counter()
            for c in chunks: s.write(c)
            t1 = time.perf_counter()
            r = query(s, CMD_VERSION)
            t2 = time.perf_counter()
            assert len(r) == 32, "reply lost"
            wr.append((t1 - t0) * 1e3); conf.append((t2 - t0) * 1e3)
            time.sleep(0.02)
        print(json.dumps({mode: {'write_call_ms_median': round(st.median(wr), 3), 'confirmed_ms_median': round(st.median(conf), 2)}}), flush=True)
        n = 40
        s.reset_input_buffer(); t0 = time.perf_counter()
        for _ in range(n):
            for c in chunks: s.write(c)
        r = query(s, CMD_VERSION); total = time.perf_counter() - t0
        out[mode] = {
            "bytes_per_frame": sum(len(c) for c in chunks), "writes_per_frame": len(chunks),
            "write_call_ms": {"median": round(st.median(wr), 3), "p95": round(pct(wr, .95), 3), "max": round(max(wr), 3)},
            "confirmed_ms": {"median": round(st.median(conf), 2), "p95": round(pct(conf, .95), 2)},
            "sustained_fps": round(n / total, 1), "sustained_reply_ok": len(r) == 32,
        }
print(json.dumps(out, indent=1))
