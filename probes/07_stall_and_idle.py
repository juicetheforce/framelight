"""(A) What writes do when the device stalls; (B) what the panel does when
the host stops sending.

A: send Sleep (the firmware then blocks USB for its fade-out, about
   brightness/5 x 100 ms), immediately send frames with a NON-blocking port
   (write_timeout=0) and record how many bytes the kernel accepts before
   it refuses, then with a 100 ms write timeout record what happens.
B: draw a dim static gradient, send nothing for T seconds, then time a
   Version query. A slow reply (>500 ms) means the panel had gone to sleep
   on its own (reply waits for the wake fade); a fast one means it was awake.
Usage: 07_stall_and_idle.py <port-suffix> [T1 T2 ...]
"""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(__file__))
import serial
from _matrix import SafeMatrices, cmd, frame_packets, gradient, query, short, CMD_VERSION, CMD_SLEEP

target = sys.argv[1]; idles = [float(x) for x in sys.argv[2:]] or [50, 70]
out = {"port": target}
with SafeMatrices() as m:
    path, s = next((p, s) for p, s in m.ports.items() if short(p).startswith(f"0:{target}:"))
    s.timeout = 8.0; query(s, CMD_VERSION)
    g = gradient(peak=60)
    for p in frame_packets(g): s.write(p)
    query(s, CMD_VERSION)
    # A1: non-blocking
    s.write(cmd(CMD_SLEEP, 1)); s.flush()
    s.write_timeout = 0
    accepted, t0, refusals = 0, time.perf_counter(), 0
    blob = b"".join(frame_packets([0] * 306))
    while time.perf_counter() - t0 < 0.3:
        n = s.write(blob) or 0
        accepted += n
        if n < len(blob): refusals += 1
    out["A_nonblocking_bytes_accepted_in_300ms_during_fade"] = accepted
    out["A_nonblocking_short_writes"] = refusals
    s.write_timeout = 8.0; s.timeout = 8.0
    query(s, CMD_VERSION)  # drain + wake; draw gradient back
    for p in frame_packets(g): s.write(p)
    query(s, CMD_VERSION)
    # A2: timed write during fade
    s.write(cmd(CMD_SLEEP, 1)); s.flush()
    s.write_timeout = 0.1
    t0 = time.perf_counter(); res = []
    for i in range(200):
        try:
            s.write(frame_packets(g)[0])
        except serial.SerialTimeoutException:
            res.append(round((time.perf_counter() - t0) * 1e3)); break
    out["A_timed_write_100ms"] = {"writes_ok_before_timeout": i, "timeout_raised_at_ms": res[0] if res else None}
    s.write_timeout = 8.0; s.reset_output_buffer(); query(s, CMD_VERSION)
    print(json.dumps(out), flush=True)
    # B: idle behaviour
    for T in idles:
        for p in frame_packets(g): s.write(p)
        query(s, CMD_VERSION)
        print(f"idle {T}s ...", flush=True)
        time.sleep(T)
        t0 = time.perf_counter(); r = query(s, CMD_VERSION)
        ms = round((time.perf_counter() - t0) * 1e3, 1)
        out[f"B_reply_ms_after_{int(T)}s_idle"] = ms
        print(json.dumps({f"idle_{T}s_reply_ms": ms, "asleep": ms > 500}), flush=True)
print(json.dumps(out, indent=1))
