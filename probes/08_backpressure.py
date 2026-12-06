"""Can a sender see the device falling behind, so it can drop frames
instead of queueing them? Sends full frames at a target rate that is too
fast for the device (20 fps), checking out_waiting (TIOCOUTQ: bytes still
queued in the kernel) before each frame and skipping the frame when it is
non-zero. Records frames sent vs skipped, out_waiting samples, and the
latency of a final Version query (low = no backlog built up).
Content: a slowly moving soft bar (no flashing).
"""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(__file__))
from _matrix import SafeMatrices, frame_packets, bar, query, short, CMD_VERSION

target = sys.argv[1] if len(sys.argv) > 1 else "3.3"
fps, dur = 20.0, 10.0
with SafeMatrices() as m:
    path, s = next((p, s) for p, s in m.ports.items() if short(p).startswith(f"0:{target}:"))
    s.timeout = 8.0; query(s, CMD_VERSION); s.write_timeout = 0.25
    sent = skipped = 0; ow = []
    t0 = time.monotonic(); nxt = t0
    while time.monotonic() - t0 < dur:
        q = s.out_waiting; ow.append(q)
        if q == 0:
            pos = 3 + (time.monotonic() - t0) * 3.0 % 28  # ~3 rows/s
            for p in frame_packets(bar(pos, peak=70)): s.write(p)
            sent += 1
        else:
            skipped += 1
        nxt += 1 / fps; time.sleep(max(0, nxt - time.monotonic()))
    t = time.perf_counter(); r = query(s, CMD_VERSION)
    out = {"port": target, "target_fps": fps, "seconds": dur, "frames_sent": sent, "frames_skipped": skipped,
           "effective_fps": round(sent / dur, 1), "out_waiting_max": max(ow),
           "out_waiting_nonzero_fraction": round(sum(1 for x in ow if x) / len(ow), 2),
           "final_query_ms": round((time.perf_counter() - t) * 1e3, 1), "reply_ok": len(r) == 32}
print(json.dumps(out, indent=1))
