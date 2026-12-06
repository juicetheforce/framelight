"""Suspend/resume behaviour. Keeps both panels showing a slow, dim moving
bar (~2 fps) and logs JSON lines for: write errors, port close/reopen,
by-path -> ttyACM mapping changes, and time gaps (CLOCK_BOOTTIME jumps
ahead of CLOCK_MONOTONIC across a system suspend). On any error the port
is closed and reopened by its by-path name once per second.
Stops on a stop file ($TMPDIR/framelight-suspend.stop) or timeout; parks
both panels on exit. Usage: 09_suspend.py [timeout_s] > log.jsonl
"""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(__file__))
from _matrix import frame_packets, bar, open_port, park, query, short, matrix_ports, CMD_VERSION

LINKS = {"left": "usb-0:4.2:1.0", "right": "usb-0:3.3:1.0"}
timeout = float(sys.argv[1]) if len(sys.argv) > 1 else 600
stop = os.path.join(os.environ.get("TMPDIR", "/tmp"), "framelight-suspend.stop")

def log(**kw):
    kw["t_mono"] = round(time.monotonic(), 3); kw["t_boot"] = round(time.clock_gettime(time.CLOCK_BOOTTIME), 3)
    print(json.dumps(kw), flush=True)

def path_for(tag):
    return next((p for p in matrix_ports() if p.endswith(LINKS[tag])), None)

def mapping():
    return {t: (os.path.basename(os.path.realpath(p)) if (p := path_for(t)) else None) for t in LINKS}

ports = {t: None for t in LINKS}
def try_open(tag):
    p = path_for(tag)
    if not p:
        return None
    try:
        s = open_port(p, 0.5); s.timeout = 8.0
        t0 = time.monotonic(); r = query(s, CMD_VERSION); s.timeout = 0.5
        log(ev="opened", side=tag, tty=os.path.basename(os.path.realpath(p)), wake_reply_ms=round((time.monotonic() - t0) * 1e3), reply_len=len(r))
        return s
    except Exception as e:
        log(ev="open_failed", side=tag, err=repr(e)); return None

last_map, last_gap = mapping(), time.clock_gettime(time.CLOCK_BOOTTIME) - time.monotonic()
log(ev="start", mapping=last_map)
t0 = time.monotonic()
try:
    for t in LINKS: ports[t] = try_open(t)
    i = 0
    while time.monotonic() - t0 < timeout and not os.path.exists(stop):
        gap = time.clock_gettime(time.CLOCK_BOOTTIME) - time.monotonic()
        if gap - last_gap > 1.0:
            log(ev="suspend_detected", slept_s=round(gap - last_gap, 1)); last_gap = gap
        m = mapping()
        if m != last_map:
            log(ev="mapping_changed", mapping=m); last_map = m
        for t, s in ports.items():
            if s is None:
                ports[t] = try_open(t); continue
            try:
                for p in frame_packets(bar(3 + (i * 0.5) % 28, peak=60)): s.write(p)
            except Exception as e:
                log(ev="write_error", side=t, err=repr(e))
                try: s.close()
                except Exception: pass
                ports[t] = None
        i += 1
        time.sleep(0.5)
finally:
    for t, s in ports.items():
        if s: park(s); s.close()
    if os.path.exists(stop): os.remove(stop)
    log(ev="end")
