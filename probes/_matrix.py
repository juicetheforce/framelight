"""Shared helpers for LED Matrix discovery probes (not a probe itself).

Safety rules baked in here, so individual probes cannot forget them:
  * every port is opened with a read timeout and a write timeout;
  * the bootloader (0x02) and panic (0x05) commands cannot be built;
  * `SafeMatrices` blanks every panel and puts it to sleep on exit, including
    on an exception, Ctrl-C or SIGTERM.

Protocol reference: FrameworkComputer/inputmodule-rs, commands.md and
fl16-inputmodules/src/control.rs. Every command is 0x32 0xAC <id> <params>.
Queries answer with exactly 32 bytes; setters answer nothing.
"""

from __future__ import annotations

import glob
import os
import signal
import sys
import time

import serial

W, H = 9, 34
MAGIC = b"\x32\xac"
CMD_BRIGHTNESS = 0x00
CMD_SLEEP = 0x03
CMD_DRAW_BW = 0x06
CMD_STAGE_COL = 0x07
CMD_FLUSH = 0x08
CMD_VERSION = 0x20
FORBIDDEN = {0x02, 0x05}  # bootloader, panic: never sent
RESPONSE_LEN = 32


def cmd(cid: int, *params: int) -> bytes:
    if cid in FORBIDDEN:
        raise ValueError(f"command 0x{cid:02x} is forbidden in probes")
    return MAGIC + bytes([cid, *params])


def stage_col(x: int, values) -> bytes:
    return cmd(CMD_STAGE_COL, x, *(max(0, min(255, int(v))) for v in values))


def frame_packets(pixels) -> list[bytes]:
    """pixels: row-major list of W*H ints -> 9 StageCol packets + Flush."""
    pk = [stage_col(x, [pixels[y * W + x] for y in range(H)]) for x in range(W)]
    pk.append(cmd(CMD_FLUSH, 0))
    return pk


def blank() -> list[int]:
    return [0] * (W * H)


def matrix_ports() -> list[str]:
    """Stable by-path names for every LED Matrix (by-id collides: both modules
    report the same USB serial number on this machine)."""
    out = []
    for link in sorted(glob.glob("/dev/serial/by-path/*-usb-0:*")):
        tty = os.path.basename(os.path.realpath(link))
        sysdev = os.path.realpath(f"/sys/class/tty/{tty}/device/..")
        try:
            vid = open(f"{sysdev}/idVendor").read().strip()
            pid = open(f"{sysdev}/idProduct").read().strip()
        except OSError:
            continue
        if (vid, pid) == ("32ac", "0020"):
            out.append(link)
    return out


def short(link: str) -> str:
    """'usb-0:3.3:1.0' style label: port topology only, nothing personal."""
    return link.rsplit("-usb-", 1)[-1]


def open_port(path: str, timeout: float = 0.5) -> serial.Serial:
    s = serial.Serial(path, 115200, timeout=timeout, write_timeout=timeout, exclusive=True)
    s.reset_input_buffer()
    return s


def query(s: serial.Serial, cid: int) -> bytes:
    s.reset_input_buffer()
    s.write(cmd(cid))
    s.flush()
    return s.read(RESPONSE_LEN)


def send_frame(s: serial.Serial, pixels, combined: bool = False) -> None:
    pk = frame_packets(pixels)
    if combined:
        s.write(b"".join(pk))
    else:
        for p in pk:
            s.write(p)


def park(s: serial.Serial) -> None:
    """Leave the panel blank and asleep. Best effort, never raises."""
    if not getattr(s, "is_open", True):
        return
    try:
        s.write_timeout = 8.0  # a sleeping panel blocks USB during its wake fade
        s.reset_output_buffer()
        for p in frame_packets(blank()):
            s.write(p)
            time.sleep(0.003)
        s.write(cmd(CMD_SLEEP, 1))
        s.flush()
    except Exception as e:  # noqa: BLE001 - cleanup must not mask the original error
        print(f"[park] {getattr(s, 'port', '?')}: {e!r}", file=sys.stderr)


class SafeMatrices:
    """Context manager: open all (or given) matrices, park them all on exit."""

    def __init__(self, paths=None, timeout: float = 0.5):
        self.paths = paths or matrix_ports()
        self.timeout = timeout
        self.ports: dict[str, serial.Serial] = {}

    def __enter__(self):
        self._old = signal.signal(signal.SIGTERM, self._sigterm)
        for p in self.paths:
            self.ports[p] = open_port(p, self.timeout)
        return self

    @staticmethod
    def _sigterm(signum, frame):
        raise KeyboardInterrupt("SIGTERM")

    def __exit__(self, *exc):
        # Ignore further SIGTERM/SIGINT while parking: a repeated signal
        # (e.g. from both `timeout` and pkill) must not abort the cleanup.
        old_int = signal.signal(signal.SIGINT, signal.SIG_IGN)
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        for s in self.ports.values():
            park(s)
            try:
                s.close()
            except Exception:  # noqa: BLE001
                pass
        signal.signal(signal.SIGTERM, self._old)
        signal.signal(signal.SIGINT, old_int)
        return False


def gradient(phase: float = 0.0, peak: int = 120) -> list[int]:
    """Slow vertical gradient, no flashing: brightness varies smoothly by row."""
    import math
    px = []
    for y in range(H):
        v = int(peak * (0.5 + 0.5 * math.sin(2 * math.pi * (y / H + phase))))
        px.extend([v] * W)
    return px


def bar(pos: float, peak: int = 120, width: float = 4.0) -> list[int]:
    """A soft horizontal bar centred on row `pos` (float), rest dark."""
    px = []
    for y in range(H):
        d = abs(y - pos)
        v = int(peak * max(0.0, 1.0 - d / width))
        px.extend([v] * W)
    return px
