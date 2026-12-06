"""VIA RGB Matrix lighting on the Framework 16 keyboard, read then
temporarily change and restore, NEVER saved.

Protocol (verified against FrameworkComputer/qmk_hid src/via.rs and
src/raw_hid.rs): raw HID interface with usage page 0xFF60; 32-byte reports;
byte 0 of a reply echoes the command id (0xFF = unhandled).
  0x01 GetProtocolVersion          -> reply[1:3] big-endian u16
  0x08 CustomGetValue [ch, id]     -> reply[3:] value bytes
  0x07 CustomSetValue [ch, id, v…]
  channel 3 = RGB Matrix; value ids 1 brightness (0-255), 2 effect,
  3 effect speed (0-255), 4 colour (hue, saturation)
Only those three command ids can be built here. CustomSave (0x09),
EepromReset (0x0A) and BootloaderJump (0x0B) are refused, so nothing
persists across a keyboard power cycle.

Modes:
  read          read protocol version and the four lighting values
  test <what>   what = brightness | effect | speed | colour: change that one
                value slightly for HOLD seconds, read back, restore, read back
Brightness does not round-trip exactly (see restore()).
Originals are written to $TMPDIR/framelight-via-originals.json before any
change, and restored on normal exit, exception, Ctrl-C or SIGTERM.
Every read has a 1 s timeout (select on a non-blocking fd).
"""
import glob, json, os, select, signal, sys, time

ALLOWED = {0x01, 0x07, 0x08}
CH_RGB_MATRIX = 3
BRIGHTNESS, EFFECT, SPEED, COLOUR = 1, 2, 3, 4
HOLD = 4.0
ORIG_FILE = os.path.join(os.environ.get("TMPDIR", "/tmp"), "framelight-via-originals.json")


def find_raw_hid():
    """hidraw node of a 32ac device whose descriptor starts with usage page 0xFF60."""
    for node in sorted(glob.glob("/sys/class/hidraw/hidraw*")):
        dev = os.path.realpath(f"{node}/device"); usb = os.path.dirname(os.path.dirname(dev))
        try:
            if open(f"{usb}/idVendor").read().strip() != "32ac":
                continue
            if open(f"{usb}/idProduct").read().strip() == "0020":
                continue
            desc = open(f"{dev}/report_descriptor", "rb").read()
        except OSError:
            continue
        if desc[:3] == b"\x06\x60\xff":
            return "/dev/" + os.path.basename(node), open(f"{usb}/idProduct").read().strip()
    return None, None


class Via:
    def __init__(self, path, report_len=33):
        self.fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
        self.report_len = report_len  # report-id byte + 32 data bytes (standard QMK)
        self.drain()

    def drain(self):
        while select.select([self.fd], [], [], 0)[0]:
            try:
                os.read(self.fd, 64)
            except BlockingIOError:
                break

    def xfer(self, cmd_id, *payload, reply=True, timeout=1.0):
        if cmd_id not in ALLOWED:
            raise ValueError(f"VIA command 0x{cmd_id:02x} is not allowed in this probe")
        data = bytes([0x00, cmd_id, *payload]).ljust(self.report_len, b"\x00")
        self.drain()
        _, w, _ = select.select([], [self.fd], [], timeout)
        if not w:
            raise TimeoutError("hid write not ready")
        os.write(self.fd, data)
        if not reply:
            return None
        t_end = time.monotonic() + timeout
        while (left := t_end - time.monotonic()) > 0:
            if select.select([self.fd], [], [], left)[0]:
                r = os.read(self.fd, 64)
                if r and r[0] == cmd_id:
                    return r
                if r and r[0] == 0xFF:
                    raise RuntimeError("keyboard replied 'unhandled' (0xFF)")
        raise TimeoutError(f"no reply to 0x{cmd_id:02x}")

    def protocol(self):
        r = self.xfer(0x01); return int.from_bytes(r[1:3], "big")

    def get(self, vid):
        r = self.xfer(0x08, CH_RGB_MATRIX, vid)
        if r[1] != CH_RGB_MATRIX or r[2] != vid:
            raise RuntimeError(f"unexpected reply {r[:6].hex()}")
        return list(r[3:5]) if vid == COLOUR else r[3]

    def set(self, vid, value):
        vals = value if isinstance(value, (list, tuple)) else [value]
        # Custom set: ack is an echo of the command; read it so it does not linger.
        self.xfer(0x07, CH_RGB_MATRIX, vid, *vals)

    def read_all(self):
        return {"brightness": self.get(BRIGHTNESS), "effect": self.get(EFFECT),
                "speed": self.get(SPEED), "colour_hue_sat": self.get(COLOUR)}


def main():
    path, pid = find_raw_hid()
    if not path:
        print(json.dumps({"error": "no 32ac raw HID (0xFF60) interface found"})); return 1
    mode = sys.argv[1] if len(sys.argv) > 1 else "read"
    v = Via(path)
    out = {"node": path, "pid": pid}
    try:
        out["protocol_version"] = f"0x{v.protocol():04X}"
    except TimeoutError:
        # qmk_hid writes 32 bytes total (report id + 31): try its framing too
        v.report_len = 32
        out["protocol_version"] = f"0x{v.protocol():04X}"
    out["report_len_used"] = v.report_len
    orig = v.read_all()
    out["original"] = orig
    if mode == "read":
        print(json.dumps(out)); return 0

    what = sys.argv[2]
    json.dump(orig, open(ORIG_FILE, "w"))

    def restore():
        # Only re-send values that differ: brightness does not round-trip
        # (firmware reads back set-1 for many values), so re-sending an
        # unchanged brightness would drift it. For brightness, step the set
        # value up until the read-back matches the original.
        now = v.read_all()
        for key, vid in (("effect", EFFECT), ("speed", SPEED), ("colour_hue_sat", COLOUR)):
            if now[key] != orig[key]:
                v.set(vid, orig[key])
        if now["brightness"] != orig["brightness"]:
            for cand in range(orig["brightness"], min(255, orig["brightness"] + 3) + 1):
                v.set(BRIGHTNESS, cand)
                if v.get(BRIGHTNESS) == orig["brightness"]:
                    break
        return v.read_all()

    def on_term(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, on_term)
    try:
        if what == "brightness":
            b = orig["brightness"]; new = b - 40 if b >= 60 else b + 40
            vid, val = BRIGHTNESS, max(0, min(255, new))
        elif what == "effect":
            vid, val = EFFECT, 2 if orig["effect"] == 1 else 1  # 1 = solid colour (static)
        elif what == "speed":
            vid, val = SPEED, (orig["speed"] + 64) % 256
        elif what == "colour":
            h, s = orig["colour_hue_sat"]; vid, val = COLOUR, [(h + 24) % 256, s]
        else:
            raise SystemExit(f"unknown test {what}")
        t0 = time.perf_counter(); v.set(vid, val); out["set_ack_ms"] = round((time.perf_counter() - t0) * 1e3, 2)
        out["changed_to"] = val
        out["read_back_after_set"] = v.get(vid)
        time.sleep(HOLD)
    finally:
        out["restored"] = restore()
        out["restore_ok"] = out["restored"] == orig
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
