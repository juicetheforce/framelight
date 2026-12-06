"""LED Matrix basics: enumerate modules by stable by-path name, listen for
unsolicited output, then query firmware version, brightness and sleep state.

Measures: device paths, firmware version (decoded per commands.md), whether
the module sends anything without being asked, query round-trip time.
Note: any command wakes a sleeping panel and the firmware blocks USB during a
fade-in (brightness +5 per 100 ms), so the first query gets a long timeout and
its latency is the wake time. Side effect: queries wake a sleeping panel; all panels are parked (blank and
asleep) on exit by SafeMatrices.
"""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(__file__))
from _matrix import SafeMatrices, query, short, CMD_VERSION, CMD_BRIGHTNESS, CMD_SLEEP

def decode_version(r: bytes) -> str:
    if len(r) < 3:
        return f"short reply {r.hex()}"
    major, minor, patch = r[0], r[1] >> 4, r[1] & 0x0F
    return f"{major}.{minor}.{patch}" + (" (pre-release)" if r[2] else "")

results = {}
with SafeMatrices() as m:
    for path, s in m.ports.items():
        r = {"by_path": short(path), "tty": os.path.basename(os.path.realpath(path))}
        s.timeout = 1.0
        r["unsolicited_bytes_in_1s"] = len(s.read(64))  # before sending anything
        s.timeout = 8.0  # first command may wait for the blocking fade-in
        for name, cid in (("version", CMD_VERSION), ("brightness", CMD_BRIGHTNESS), ("sleeping", CMD_SLEEP)):
            t0 = time.perf_counter()
            resp = query(s, cid)
            r[f"{name}_rtt_ms"] = round((time.perf_counter() - t0) * 1000, 2)
            r[f"{name}_raw_len"] = len(resp)
            s.timeout = 0.5
            if name == "version":
                r["version"] = decode_version(resp)
            elif resp:
                r[name] = resp[0]
        results[path] = r
        print(json.dumps(r))
