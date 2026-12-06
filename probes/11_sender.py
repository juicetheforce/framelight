"""Minimal LED Matrix sender used for the load measurements.

Design under test: the main thread renders at --fps into a one-slot
"latest frame" mailbox per module; one writer thread per module sends the
newest frame (stale frames are overwritten, never queued) with a 0.5 s
write timeout. Both modules run in parallel.

  --mode full     every rendered frame is sent whole (9 StageCol + Flush)
  --mode changed  only columns that differ from the last frame SENT, plus
                  Flush; nothing when unchanged, except a Flush keepalive
                  every 30 s so the firmware's 60 s auto-sleep never fires
  --anim static   a dim vertical gradient that never changes
  --anim bar      a soft horizontal bar drifting ~3 rows/s (all 9 columns
                  change whenever it moves)
  --anim <id>     any upstream animation id from reference/led-matrix
Prints a JSON line of counters on exit; panels are parked on exit.
Usage: 11_sender.py --mode full --fps 20 --anim bar --seconds 70
"""
import argparse, json, os, sys, threading, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import serial
from _matrix import SafeMatrices, cmd, stage_col, query, short, bar, gradient, CMD_FLUSH, CMD_VERSION, W, H

ap = argparse.ArgumentParser()
ap.add_argument("--mode", choices=["full", "changed"], default="full")
ap.add_argument("--fps", type=float, default=20)
ap.add_argument("--anim", default="bar")
ap.add_argument("--seconds", type=float, default=70)
a = ap.parse_args()

if a.anim not in ("bar", "static"):
    sys.path.insert(0, os.path.join(HERE, "..", "reference", "led-matrix"))
    from matrix_deck.anim import create_animation
    from matrix_deck.canvas import Canvas

KEEPALIVE = 30.0


class Writer(threading.Thread):
    def __init__(self, port, mode, stop):
        super().__init__(daemon=True)
        self.s, self.mode, self.stop = port, mode, stop
        self.cv = threading.Condition()
        self.pending = None
        self.last_sent = None
        self.last_tx = time.monotonic()
        self.stats = {"frames_in": 0, "frames_sent": 0, "frames_dropped": 0, "commands": 0, "timeouts": 0, "keepalives": 0}

    def offer(self, px):
        with self.cv:
            if self.pending is not None:
                self.stats["frames_dropped"] += 1
            self.pending = px
            self.stats["frames_in"] += 1
            self.cv.notify()

    def packets(self, px):
        if self.mode == "full" or self.last_sent is None:
            cols = range(W)
        else:
            cols = [x for x in range(W) if any(px[y * W + x] != self.last_sent[y * W + x] for y in range(H))]
        if not cols:
            return []
        return [stage_col(x, [px[y * W + x] for y in range(H)]) for x in cols] + [cmd(CMD_FLUSH, 0)]

    def run(self):
        while not self.stop.is_set():
            with self.cv:
                self.cv.wait_for(lambda: self.pending is not None or self.stop.is_set(), timeout=1.0)
                px, self.pending = self.pending, None
            pk = self.packets(px) if px is not None else []
            if not pk and self.mode == "changed" and time.monotonic() - self.last_tx > KEEPALIVE:
                pk = [cmd(CMD_FLUSH, 0)]
                self.stats["keepalives"] += 1
            if not pk:
                continue
            try:
                for p in pk:
                    self.s.write(p)
                self.stats["commands"] += len(pk)
                if px is not None:
                    self.last_sent = px
                    self.stats["frames_sent"] += 1
                self.last_tx = time.monotonic()
            except serial.SerialTimeoutException:
                self.stats["timeouts"] += 1
                self.last_sent = None  # unknown device state: resend whole next time


def render(t, canvas_state):
    if a.anim == "static":
        return gradient(peak=60)
    if a.anim == "bar":
        return bar(3 + (t * 3.0) % 28, peak=60)
    anim, canvas, last = canvas_state
    anim.step(t - last[0], canvas)
    last[0] = t
    return list(canvas.pixels)


stop = threading.Event()
writers = {}
with SafeMatrices() as m:
    try:
        for p, s in m.ports.items():
            s.timeout = 8.0
            query(s, CMD_VERSION)  # wake each panel and wait out the fade
            s.timeout, s.write_timeout = 0.5, 0.5
            w = Writer(s, a.mode, stop)
            writers[short(p)] = w
            w.start()
        states = {k: (None if a.anim in ("bar", "static") else (create_animation(a.anim), Canvas(), [0.0])) for k in writers}
        t0 = time.monotonic()
        nxt = t0
        ticks = 0
        while time.monotonic() - t0 < a.seconds:
            t = time.monotonic() - t0
            for k, w in writers.items():
                w.offer(render(t, states[k]))
            ticks += 1
            nxt += 1 / a.fps
            time.sleep(max(0.0, nxt - time.monotonic()))
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        for w in writers.values():
            with w.cv:
                w.cv.notify()
            w.join(timeout=2)
        elapsed = time.monotonic() - t0 if "t0" in dir() else 0
        print(json.dumps({"mode": a.mode, "fps": a.fps, "anim": a.anim, "elapsed_s": round(elapsed, 1),
                          "per_module": {k: dict(w.stats, sent_fps=round(w.stats["frames_sent"] / max(elapsed, 1e-9), 2),
                                                 commands_per_s=round(w.stats["commands"] / max(elapsed, 1e-9), 2))
                                         for k, w in writers.items()}}), flush=True)
