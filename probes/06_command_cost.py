"""Per-command device cost, and whether the two modules work in parallel.

The firmware refreshes the whole LED driver after every command
(ledmatrix/src/main.rs: fill_grid_pixels after handle_command), so cost
should scale with command count. For each command type, sends K copies then
one Version query and reports device-confirmed ms per command. Content is a
static dim gradient or blank; nothing flashes.
Then sends full frames to both modules from two threads at once and compares
the per-frame time with the single-module time.
"""
import json, os, statistics as st, sys, threading, time
sys.path.insert(0, os.path.dirname(__file__))
from _matrix import (SafeMatrices, cmd, stage_col, frame_packets, gradient, query, short,
                     CMD_VERSION, CMD_FLUSH, CMD_BRIGHTNESS, CMD_DRAW_BW, H)

K = 20
def per_cmd(s, packet, k=K):
    s.reset_input_buffer(); t0 = time.perf_counter()
    for _ in range(k): s.write(packet)
    r = query(s, CMD_VERSION); dt = (time.perf_counter() - t0) * 1e3
    assert len(r) == 32
    return dt

out = {}
with SafeMatrices() as m:
    ports = dict(sorted(m.ports.items()))
    for s in ports.values():
        s.timeout = 8.0; query(s, CMD_VERSION); s.timeout = 2.0
    s = next(v for p, v in ports.items() if "3.3" in p)
    base = st.median(per_cmd(s, cmd(CMD_VERSION), 0) for _ in range(10))
    out["query_only_ms"] = round(base, 2)
    g = gradient(peak=60)
    col = stage_col(4, [g[y * 9 + 4] for y in range(H)])
    for name, pk in [("version_query", cmd(CMD_VERSION)), ("stage_col", col),
                     ("flush", cmd(CMD_FLUSH, 0)), ("brightness_set_51", cmd(CMD_BRIGHTNESS, 51)),
                     ("draw_bw_blank", cmd(CMD_DRAW_BW, *([0] * 39)))]:
        s.timeout = 3.0
        if name == "version_query":
            s.reset_input_buffer(); t0 = time.perf_counter()
            for _ in range(K): query(s, CMD_VERSION)
            out[name] = round((time.perf_counter() - t0) * 1e3 / K, 2)
        else:
            out[name] = round((per_cmd(s, pk) - base) / K, 2)
        print(name, out[name], flush=True)
    # restore a sane frame before the parallel test
    for p in frame_packets(g): s.write(p)
    def frames(sp, n, res, key):
        t0 = time.perf_counter()
        for _ in range(n):
            for p in frame_packets(g): sp.write(p)
        query(sp, CMD_VERSION)
        res[key] = round((time.perf_counter() - t0) * 1e3 / n, 1)
    single, both = {}, {}
    frames(s, 15, single, "right")
    ts = [threading.Thread(target=frames, args=(sp, 15, both, short(p))) for p, sp in ports.items()]
    [t.start() for t in ts]; [t.join() for t in ts]
    out["frame_ms_single_module"] = single["right"]
    out["frame_ms_each_when_both_in_parallel"] = both
print(json.dumps(out, indent=1))
