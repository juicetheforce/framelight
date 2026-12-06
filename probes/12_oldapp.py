"""Reproduce the upstream app's load pattern with its own code, safely.

Runs Neotech3000/led-matrix's own Deck engine (default animations flappy +
fishtank, 20 fps, sequential left-then-right blocking writes) and, with
--serve, its own HTTP server, exactly as its __main__ wires them. Two
deliberate changes, for safety only:
  * hardware.open_serial is replaced by a pyserial port with a 1 s write
    timeout (upstream has none), so no write can hang the probe;
  * brightness is 51 instead of upstream's 180; HOME should point at a
    scratch directory so the upstream library file is not touched.
On exit (timeout/SIGTERM) the engine is stopped and both panels parked.

  12_oldapp.py run [--serve] [--seconds N]   prints {"port": ...} if serving
  12_oldapp.py poll <port> [--seconds N]     emulates the upstream web UI's
      network pattern: GET /api/frame, wait 50 ms, repeat; /api/theme
      every 3 s (web/app.js tick()/refreshTheme). DOM/canvas work is not
      emulated; that is the browser's share, measured separately.
"""
import argparse, json, os, signal, sys, threading, time, urllib.request
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "reference", "led-matrix"))

ap = argparse.ArgumentParser()
ap.add_argument("what", choices=["run", "poll"])
ap.add_argument("port", nargs="?", type=int)
ap.add_argument("--serve", action="store_true")
ap.add_argument("--seconds", type=float, default=70)
a = ap.parse_args()


def sigterm(*_):
    raise KeyboardInterrupt


signal.signal(signal.SIGTERM, sigterm)

if a.what == "poll":
    base = f"http://127.0.0.1:{a.port}"
    n = 0; t0 = time.monotonic(); last_theme = 0.0; nbytes = 0
    try:
        while time.monotonic() - t0 < a.seconds:
            with urllib.request.urlopen(base + "/api/frame", timeout=2) as r:
                nbytes += len(r.read())
            n += 1
            if time.monotonic() - last_theme > 3:
                urllib.request.urlopen(base + "/api/theme", timeout=2).read(); last_theme = time.monotonic()
            time.sleep(0.05)
    except KeyboardInterrupt:
        pass
    dt = time.monotonic() - t0
    print(json.dumps({"requests_per_s": round(n / dt, 1), "bytes_per_frame_response": nbytes // max(n, 1)}))
    sys.exit(0)

import serial
from _matrix import matrix_ports, park
from matrix_deck import hardware
from matrix_deck.engine import Deck
from matrix_deck.server import make_server


class TimedPort:
    def __init__(self, path):
        self.s = serial.Serial(path, 115200, timeout=0.5, write_timeout=1.0, exclusive=True)

    def write(self, data):
        self.s.write(data)  # SerialTimeoutException is an OSError, as upstream expects

    def close(self):
        self.s.close()


opened = []


def open_serial(path):
    p = TimedPort(path); opened.append(p); return p


hardware.open_serial = open_serial
ports = sorted(matrix_ports())
left = next(p for p in ports if p.endswith("4.2:1.0"))
right = next(p for p in ports if p.endswith("3.3:1.0"))
deck = Deck(fps=20.0, brightness=51, pin_left=left, pin_right=right)
httpd = None
try:
    deck.ensure_library()
    info = deck.attach_hardware()
    deck.start()
    if a.serve:
        httpd = make_server(deck, "127.0.0.1", 0)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        print(json.dumps({"port": httpd.server_address[1], "hw": info}), flush=True)
    time.sleep(a.seconds)
except KeyboardInterrupt:
    pass
finally:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)  # a 2nd SIGTERM must not abort parking
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    if httpd:
        httpd.shutdown()
    deck._stop.set()
    if deck._thread:
        deck._thread.join(timeout=3)
    for p in opened:
        try:
            p.s.write_timeout = 8.0
            park(p.s); p.s.close()
        except Exception as e:  # noqa: BLE001
            print(f"park failed: {e!r}", file=sys.stderr)
    print(json.dumps({"stopped": True}), flush=True)
