"""Identify which module is physically left/right: lights ONE module (chosen
by by-path suffix, e.g. 3.3) with a dim static vertical gradient, leaves the
other parked, holds until a stop file appears or the timeout expires, then
parks both. Usage: 03_identify.py <port-suffix> [timeout_s]
"""
import os, sys, time
sys.path.insert(0, os.path.dirname(__file__))
from _matrix import SafeMatrices, send_frame, gradient, short, park, query, CMD_VERSION

want, timeout = sys.argv[1], float(sys.argv[2] if len(sys.argv) > 2 else 120)
stop = os.path.join(os.environ.get("TMPDIR", "/tmp"), "framelight-identify.stop")
with SafeMatrices() as m:
    for path, s in m.ports.items():
        if short(path).startswith(f"0:{want}:"):
            s.timeout = 8.0
            query(s, CMD_VERSION)  # wake first and wait out the blocking fade-in
            send_frame(s, gradient(peak=90))
            print("lit", short(path), flush=True)
        else:
            park(s)
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout and not os.path.exists(stop):
        time.sleep(0.2)
if os.path.exists(stop):
    os.remove(stop)
print("parked all")
