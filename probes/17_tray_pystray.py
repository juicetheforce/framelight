"""Tray option A: pystray with its AppIndicator backend (PYSTRAY_BACKEND=
appindicator), which goes through PyGObject + GTK3 + libappindicator.

Shows a small square icon with a text menu: a disabled title line,
"Say hello" (logs a line) and "Quit" (exits). Logs menu events, import
time, CPU and RSS. Exits by itself after TIMEOUT s.
Needs PyGObject (gi): on Fedora from the system package python3-gobject,
so run it from a venv created with --system-site-packages.
"""
import json, os, sys, threading, time, resource
os.environ.setdefault("PYSTRAY_BACKEND", "appindicator")
T0 = time.perf_counter()
import pystray
from PIL import Image, ImageDraw
IMPORT_S = time.perf_counter() - T0
TIMEOUT = float(sys.argv[1]) if len(sys.argv) > 1 else 180


def log(**kw):
    print(json.dumps(kw), flush=True)


img = Image.new("RGBA", (22, 22), (230, 230, 230, 255))
ImageDraw.Draw(img).rectangle([0, 0, 21, 21], outline=(40, 40, 40, 255))
how = {"v": "timeout"}


def quit_(icon, item):
    how["v"] = "quit_via_menu"; log(ev="menu_click", item="Quit"); icon.stop()


icon = pystray.Icon("framelight-probe", img, "Framelight probe (pystray)", menu=pystray.Menu(
    pystray.MenuItem("Framelight tray probe (pystray/appindicator)", None, enabled=False),
    pystray.Menu.SEPARATOR,
    pystray.MenuItem("Say hello", lambda i, it: log(ev="menu_click", item="Say hello")),
    pystray.MenuItem("Quit", quit_)))
threading.Timer(TIMEOUT, icon.stop).start()
log(ev="starting", backend=type(icon).__module__, import_s=round(IMPORT_S, 3))
icon.run()
ru = resource.getrusage(resource.RUSAGE_SELF)
log(ev=how["v"]); log(ev="end", cpu_s=round(ru.ru_utime + ru.ru_stime, 3), maxrss_mb=round(ru.ru_maxrss / 1024, 1))
os._exit(0)  # the Timer thread may still be pending
