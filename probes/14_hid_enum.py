"""Enumerate hidraw nodes for vendor 32ac without sending anything.

For each /dev/hidrawN: USB VID:PID, interface number, the first usage page
in its report descriptor (0xFF60 = QMK raw HID / VIA, 0xFF31 = QMK console,
0x0001 = generic desktop, 0x000C = consumer), and whether this user can
open it read/write. Reads sysfs only; never writes to a device.
"""
import glob, json, os

def usage_pages(desc: bytes):
    pages, i = [], 0
    while i < len(desc):
        b = desc[i]; size = {0: 0, 1: 1, 2: 2, 3: 4}[b & 3]; tag = b & 0xFC
        if tag == 0x04:  # Usage Page (global)
            pages.append(int.from_bytes(desc[i + 1:i + 1 + size], "little"))
        i += 1 + size
    return pages

rows = []
for node in sorted(glob.glob("/sys/class/hidraw/hidraw*")):
    dev = os.path.realpath(f"{node}/device")
    intf = os.path.dirname(dev)
    usb = os.path.dirname(intf)
    try:
        vid = open(f"{usb}/idVendor").read().strip(); pid = open(f"{usb}/idProduct").read().strip()
    except OSError:
        continue
    if vid != "32ac":
        continue
    desc = open(f"{dev}/report_descriptor", "rb").read()
    name = "/dev/" + os.path.basename(node)
    rows.append({"node": name, "vidpid": f"{vid}:{pid}", "product": open(f"{usb}/product").read().strip(),
                 "bcdDevice": open(f"{usb}/bcdDevice").read().strip(),
                 "interface": int(open(f"{intf}/bInterfaceNumber").read(), 16),
                 "usage_pages": [f"0x{p:04X}" for p in usage_pages(desc)],
                 "user_rw": os.access(name, os.R_OK | os.W_OK)})
for r in rows:
    print(json.dumps(r))
