"""Tray option B: a direct StatusNotifierItem + com.canonical.dbusmenu menu
over the session bus, in pure Python (dbus-fast, pip-installable; no GTK,
no Qt, no system packages).

Shows a small square icon with a text menu: a disabled title line,
"Say hello" (logs a line) and "Quit" (exits). Logs every menu event and
the process's import time, CPU and RSS. Exits by itself after TIMEOUT s.
Spec: freedesktop StatusNotifierItem (KDE's org.kde.* names) and the
libdbusmenu protocol (GetLayout/Event/AboutToShow).
"""
import asyncio, json, os, sys, time
T0 = time.perf_counter()
from dbus_fast import Variant
from dbus_fast.aio import MessageBus
from dbus_fast.service import ServiceInterface, dbus_property, method, signal
from dbus_fast.constants import PropertyAccess
IMPORT_S = time.perf_counter() - T0
TIMEOUT = float(sys.argv[1]) if len(sys.argv) > 1 else 180


def log(**kw):
    print(json.dumps(kw), flush=True)


def pixmap(size=22):
    # ARGB32, network byte order: a soft white square with a dark border
    px = bytearray()
    for y in range(size):
        for x in range(size):
            edge = x in (0, size - 1) or y in (0, size - 1)
            px += bytes([255, 40, 40, 40]) if edge else bytes([255, 230, 230, 230])
    return [[size, size, bytes(px)]]


class Item(ServiceInterface):
    def __init__(self):
        super().__init__("org.kde.StatusNotifierItem")

    @dbus_property(access=PropertyAccess.READ)
    def Category(self) -> "s": return "ApplicationStatus"
    @dbus_property(access=PropertyAccess.READ)
    def Id(self) -> "s": return "framelight-probe"
    @dbus_property(access=PropertyAccess.READ)
    def Title(self) -> "s": return "Framelight probe (SNI)"
    @dbus_property(access=PropertyAccess.READ)
    def Status(self) -> "s": return "Active"
    @dbus_property(access=PropertyAccess.READ)
    def IconName(self) -> "s": return ""
    @dbus_property(access=PropertyAccess.READ)
    def IconPixmap(self) -> "a(iiay)": return pixmap()
    @dbus_property(access=PropertyAccess.READ)
    def ItemIsMenu(self) -> "b": return True
    @dbus_property(access=PropertyAccess.READ)
    def Menu(self) -> "o": return "/MenuBar"
    @dbus_property(access=PropertyAccess.READ)
    def ToolTip(self) -> "(sa(iiay)ss)": return ["", [], "Framelight probe", "direct StatusNotifierItem"]

    @method()
    def Activate(self, x: "i", y: "i"): log(ev="activate")
    @method()
    def SecondaryActivate(self, x: "i", y: "i"): log(ev="secondary_activate")
    @method()
    def ContextMenu(self, x: "i", y: "i"): log(ev="context_menu")
    @method()
    def Scroll(self, delta: "i", orientation: "s"): pass


ITEMS = {1: {"label": "Framelight tray probe (SNI)", "enabled": False},
         2: {"type": "separator"},
         3: {"label": "Say hello"},
         4: {"label": "Quit"}}


def props(i):
    return {k: Variant("b" if isinstance(v, bool) else "s", v) for k, v in ITEMS[i].items()}


class Menu(ServiceInterface):
    def __init__(self, on_quit):
        super().__init__("com.canonical.dbusmenu")
        self.on_quit = on_quit

    @dbus_property(access=PropertyAccess.READ)
    def Version(self) -> "u": return 3
    @dbus_property(access=PropertyAccess.READ)
    def TextDirection(self) -> "s": return "ltr"
    @dbus_property(access=PropertyAccess.READ)
    def Status(self) -> "s": return "normal"
    @dbus_property(access=PropertyAccess.READ)
    def IconThemePath(self) -> "as": return []

    @method()
    def GetLayout(self, parent: "i", depth: "i", names: "as") -> "u(ia{sv}av)":
        kids = [Variant("(ia{sv}av)", [i, props(i), []]) for i in ITEMS] if parent == 0 else []
        return [1, [parent, {"children-display": Variant("s", "submenu")} if parent == 0 else props(parent), kids]]

    @method()
    def GetGroupProperties(self, ids: "ai", names: "as") -> "a(ia{sv})":
        return [[i, props(i)] for i in (ids or ITEMS) if i in ITEMS]

    @method()
    def GetProperty(self, id_: "i", name: "s") -> "v":
        return props(id_).get(name, Variant("s", ""))

    @method()
    def Event(self, id_: "i", event: "s", data: "v", ts: "u"):
        self._event(id_, event)

    @method()
    def EventGroup(self, events: "a(isvu)") -> "ai":
        for id_, event, _d, _t in events:
            self._event(id_, event)
        return []

    @method()
    def AboutToShow(self, id_: "i") -> "b": return False

    @method()
    def AboutToShowGroup(self, ids: "ai") -> "aiai": return [[], []]

    @signal()
    def LayoutUpdated(self) -> "ui": return [1, 0]

    def _event(self, id_, event):
        if event != "clicked":
            return
        log(ev="menu_click", item=ITEMS.get(id_, {}).get("label"))
        if id_ == 4:
            self.on_quit()


async def main():
    done = asyncio.Event()
    bus = await MessageBus().connect()
    name = f"org.kde.StatusNotifierItem-{os.getpid()}-1"
    bus.export("/StatusNotifierItem", Item())
    bus.export("/MenuBar", Menu(done.set))
    await bus.request_name(name)
    intro = await bus.introspect("org.kde.StatusNotifierWatcher", "/StatusNotifierWatcher")
    watcher = bus.get_proxy_object("org.kde.StatusNotifierWatcher", "/StatusNotifierWatcher", intro) \
        .get_interface("org.kde.StatusNotifierWatcher")
    await watcher.call_register_status_notifier_item(name)
    log(ev="registered", bus_name="org.kde.StatusNotifierItem-<pid>-1", import_s=round(IMPORT_S, 3))
    try:
        await asyncio.wait_for(done.wait(), TIMEOUT)
        log(ev="quit_via_menu")
    except asyncio.TimeoutError:
        log(ev="timeout")
    import resource
    ru = resource.getrusage(resource.RUSAGE_SELF)
    log(ev="end", cpu_s=round(ru.ru_utime + ru.ru_stime, 3), maxrss_mb=round(ru.ru_maxrss / 1024, 1))
    bus.disconnect()


asyncio.run(main())
