"""Upstream animation catalogue: imports, cost, side effects, families.

Run with the system interpreter in isolated, no-site mode so only the
standard library is importable:
    python3 -I -S -B probes/10_catalogue.py <path-to-led-matrix-checkout> > out.json
(set HOME to a scratch dir so nothing can touch the real profile).

An audit hook BLOCKS subprocess creation, sockets, os.system and file
writes, and records which animation attempted them (so audio capture,
weather downloads, etc. show up without running). File reads under /proc
and /sys are allowed but recorded.

Per animation: 20 warm-up steps, then 200 timed steps at dt=0.05 s
(10 simulated seconds at 20 fps). Records per-step cost, whether frames
change, mean changed columns per frame (what a changed-columns-only sender
would transmit), estimated device time per frame at ~17 ms per command,
and a crude flash heuristic: count of frame-to-frame jumps in mean
luminance > 64/255 (a large fraction of full scale) in 10 s.
"""
import collections, json, os, statistics as st, sys, time

ROOT = sys.argv[1]
sys.path.insert(0, ROOT)
CURRENT = ["<import>"]
EVENTS = collections.defaultdict(set)
BLOCK = {"subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.fork", "socket.connect",
         "socket.getaddrinfo", "urllib.Request", "http.client.connect", "webbrowser.open", "ctypes.dlopen"}

class Blocked(RuntimeError):
    pass

def hook(event, args):
    if event in BLOCK:
        EVENTS[CURRENT[0]].add(event)
        raise Blocked(event)
    if event == "open":
        path, mode = str(args[0]), args[1]
        if mode and any(c in str(mode) for c in "wax+"):
            EVENTS[CURRENT[0]].add(f"write:{path[:40]}")
            raise Blocked("write")
        if path.startswith(("/proc", "/sys")):
            EVENTS[CURRENT[0]].add(f"read:{'/'.join(path.split('/')[:3])}")
    elif event == "_thread.start_new_thread":
        EVENTS[CURRENT[0]].add("thread")

sys.addaudithook(hook)
t0 = time.perf_counter()
from matrix_deck import anim
from matrix_deck.canvas import Canvas
table = anim.factories(); order = anim.animation_order()
import_s = time.perf_counter() - t0
non_stdlib = sorted(m for m, mod in sys.modules.items()
                    if getattr(mod, "__file__", None) and "site-packages" in (mod.__file__ or ""))

W, H = 9, 34
rows = []
for aid in order:
    cls = table[aid]; CURRENT[0] = aid
    r = {"id": aid, "kind": cls.kind, "module": cls.__module__.split(".")[-1],
         "generator": cls.__qualname__.split(".<locals>")[0] if "<locals>" in cls.__qualname__ else "class",
         "family": (getattr(cls, "spec", None) or {}).get("family") if isinstance(getattr(cls, "spec", None), dict) else None}
    try:
        a = cls(); c = Canvas()
        for _ in range(20): a.step(0.05, c)
        times, changed_cols, frames_changed, flashes = [], [], 0, 0
        prev = bytes(c.pixels); prev_mean = sum(prev) / len(prev)
        for _ in range(200):
            s = time.perf_counter_ns(); a.step(0.05, c); times.append(time.perf_counter_ns() - s)
            cur = bytes(c.pixels)
            if cur != prev:
                frames_changed += 1
                changed_cols.append(sum(1 for x in range(W) if any(cur[y*W+x] != prev[y*W+x] for y in range(H))))
            else:
                changed_cols.append(0)
            m = sum(cur) / len(cur)
            if abs(m - prev_mean) > 64: flashes += 1
            prev, prev_mean = cur, m
        cc = st.mean(changed_cols)
        r.update(ok=True, step_us_mean=round(st.mean(times) / 1e3, 1), step_us_max=round(max(times) / 1e3, 1),
                 frames_changed_pct=round(frames_changed / 2, 1), changed_cols_mean=round(cc, 2),
                 est_device_ms_per_frame_changed_only=round(17 * (cc + (1 if frames_changed else 0) * frames_changed / 200), 1),
                 mean_luma=round(sum(c.pixels) / len(c.pixels), 1), flash_jumps_10s=flashes)
    except Exception as e:
        r.update(ok=False, error=f"{type(e).__name__}: {str(e)[:80]}")
    r["side_effects"] = sorted(EVENTS.get(aid, ()))
    rows.append(r)
CURRENT[0] = "<end>"
print(json.dumps({"python": sys.version.split()[0], "import_s": round(import_s, 3), "count": len(rows),
                  "non_stdlib_modules_loaded": non_stdlib, "import_side_effects": sorted(EVENTS.get("<import>", ())),
                  "late_side_effects": sorted(EVENTS.get("<end>", ())), "animations": rows}))
