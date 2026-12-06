# Framelight discovery findings

Date: 2026-12-05/06. One machine, measured by probes in [`probes/`](../../probes/);
raw results in [`data/`](data/). Where something was not measured but read from
source or inferred, it says so.

## Environment (verified)

| | |
|---|---|
| Machine | Framework Laptop 16, AMD Ryzen AI 9 HX 370 (Radeon 890M), RTX 5070 Laptop GPU module |
| OS | Fedora Linux 45 (KDE Plasma Desktop Edition), Plasma 6.8.4, Wayland session |
| Kernel | 7.3.6-300.fc45.x86_64, Secure Boot enabled |
| NVIDIA driver | 620.73.04 (proprietary) |
| Python | 3.15.2 (system); probes use `.venv` (pyserial 3.5, psutil 7.2.2, dbus-fast 5.2.0) |
| 32ac devices | 2× `32ac:0020` LED Matrix (bcdDevice 0x0020), `32ac:0012` "Laptop 16 Keyboard Module - ANSI" (bcdDevice 0x0031), plus webcam `001c` and HDMI card `0002` |
| Port 43173 | not listening; no `matrix_deck` process running |
| udev | `/etc/udev/rules.d/50-framework-led-matrix.rules` (0020, uaccess) and `50-framework-qmk.rules` (0012/13/14/18/19, uaccess) are both present |

Background: during all measurements the desktop was in normal use (a Chromium
browser at ~10–16 % of one core, VS Code, KWin). System-wide numbers carry that
noise; process numbers do not. Data: [`01_env.txt`](data/01_env.txt).

---

## 1. LED Matrix basics

**What I did.** Enumerated the modules through sysfs and `/dev/serial`; queried the version, brightness
and sleep state ([`02_matrix_basics.py`](../../probes/02_matrix_basics.py)); lit one module at a time
with a dim static gradient and asked the owner which side lit
([`03_identify.py`](../../probes/03_identify.py)).

**Measured.**

| by-path name (stable) | tty during tests | side (confirmed by eye) | firmware | brightness |
|---|---|---|---|---|
| `pci-0000:c5:00.0-usb-0:4.2:1.0` | ttyACM1 | **left** | 0.2.0 (not pre-release) | 51 |
| `pci-0000:c5:00.0-usb-0:3.3:1.0` | ttyACM0 | **right** | 0.2.0 (not pre-release) | 51 |

- **Both modules report the same USB serial number.** `/dev/serial/by-id/` therefore has only
  **one** symlink for two modules (the second overwrites the first). by-id is unusable; by-path is
  the only stable name, and it encodes which bay the module is in.
- The first query to a sleeping panel took **1251 ms**; later queries took **12–25 ms**. Any command,
  including a query, wakes the panel, and the firmware blocks USB while it fades in (see §2).
- The first identify attempt, which sent a frame straight to a sleeping panel, **lit nothing**. The second
  attempt, which woke the panel with a query and waited for the reply before drawing, worked.

**Conclusion.** Address modules by by-path, and map left/right per machine (store the mapping, or let the
user swap it). Firmware 0.2.0 on both. **Confidence: high.**

## 2. LED Matrix write behaviour

**What I did.** Read the firmware (`inputmodule-rs`: `ledmatrix/src/main.rs`,
`fl16-inputmodules/src/control.rs`, `patterns.rs`), then measured
([`04_framing.py`](../../probes/04_framing.py), [`05_write_timing.py`](../../probes/05_write_timing.py),
[`06_command_cost.py`](../../probes/06_command_cost.py),
[`07_stall_and_idle.py`](../../probes/07_stall_and_idle.py),
[`08_backpressure.py`](../../probes/08_backpressure.py)). Test content was static or slow and dim throughout.

**How the firmware reads commands (source, then confirmed).** Each main-loop pass does one
64-byte `serial.read()` and parses **one command from the start of that buffer**. After *every*
command it calls `fill_grid_pixels()`, which rewrites the whole LED driver over I²C.

**Framing (10 Version queries, 3 trials each):**

| how sent | replies |
|---|---|
| 10 separate writes, back to back | 10, 10, 10 |
| 10 separate writes, 5 ms apart | 10, 10, 10 |
| one write, commands concatenated | **1, 1, 1** |
| one write, each command zero-padded to 64 bytes | 10, 10, 10 |

**Cost per command** (device-confirmed, 20 repeats): Version 16.5 ms, StageCol 17.1 ms, Flush
17.1 ms, DrawBW 17.2 ms, Brightness 32.2 ms (it refreshes twice). Bare query round trip
12.9 ms median, 25 ms p95.

**One full greyscale frame** (9 StageCol + Flush = 10 commands), right module, 30 frames:

| | write() call time (median / p95) | device-confirmed | sustained rate |
|---|---|---|---|
| 10 separate writes (346 bytes) | 137.7 / 138.2 ms | 175.8 ms | **5.9 fps** |
| 1 write, padded (640 bytes) | 139.9 / 140.6 ms | 178.0 ms | **5.9 fps** |

Both modules driven in parallel from two threads: 169.7 and 170.8 ms per frame each. They are
independent, so two modules cost no more wall time than one.

**Does the module send anything back?** Nothing unsolicited (0 bytes in 1 s of listening). Only
queries (Version, GetBrightness, GetSleep and the like) reply, always with exactly 32 bytes. Setters reply
nothing. A sender that never queries never needs to read; one that does query must read the reply.

**Slow device.** Sleep and wake are blocking fades in the firmware (brightness steps by 5 every 100 ms,
so about 1.0–1.25 s at brightness 51, and up to about 5 s at 255), and USB is not serviced during them.
- A write with a 100 ms timeout during the fade raised `SerialTimeoutException` at **113 ms**. Timeouts work.
- Non-blocking writes during the fade were **all accepted** (5,882 bytes = 17 frames, no short writes).
  cdc-acm queues about 16 write calls whatever their size, and those frames then play out seconds late.
- `out_waiting` (TIOCOUTQ) stayed **0** even while writes were blocking, so it can't serve as a backpressure signal.
- A blocking write with a timeout throttles itself: at a 20 fps target the loop settled at **6.0 fps**,
  and a final query answered in **38 ms**, so no backlog formed.

**Device gone.** Not tested by unplugging a module (see *Could not determine*). The nearest case,
suspend (§3), produced one write timeout and a clean reopen.

**Host stops sending.** The panel **holds the last frame, then auto-sleeps 60 s after the last
command** (firmware `SLEEP_TIMEOUT = 60 s`, fading to dark). Measured without looking, by timing the reply
to a query after an idle gap: awake at 45 s and 58 s, **asleep at 63 s** (reply delayed to 1251 ms by the wake fade).
Any command resets the timer. *Caveat:* the "awake" replies came back in 0.3–0.8 ms, which is too fast for a
USB round trip and was most likely a stale reply from the earlier backlog. Read them as "no wake fade", not as latency.

**Conclusions.**
- Cost scales with the **number of commands**, about 17 ms each, not with bytes or write calls.
  Ten writes versus one padded write makes no difference. Unpadded concatenation silently drops
  commands and must never be used.
- **Firmware 0.2.0 cannot show 20 fps greyscale: about 5.9 fps is the hard ceiling for full frames.**
  Sending only changed columns (k columns + Flush = 17·(k+1) ms) is the main lever. DrawBW (1-bit) is a single command (about 58 fps).
- Before drawing to a possibly sleeping panel, wake it and wait (a query, read with a timeout of a few seconds).
- A static image needs a keepalive command more often than every 60 s, or it goes dark.

**Confidence:** high for framing, per-command cost, the throughput ceiling and the 60 s sleep; medium for
unplug behaviour (inferred, not tested).

## 3. Suspend and resume

**What I did.** Ran [`09_suspend.py`](../../probes/09_suspend.py) with a slow, dim moving bar on both panels.
The owner suspended the laptop and resumed it. The probe logs write errors, tty mapping changes and
suspend gaps (CLOCK_BOOTTIME against CLOCK_MONOTONIC), and reopens a failed port by its by-path name
([`09_suspend.jsonl`](data/09_suspend.jsonl)).

**Measured.** Suspended for **71.7 s**. On resume:
- **left** port: one `Write timeout` (0.5 s timeout); closed, reopened at the **same ttyACM1**, and the
  first query answered at once with 32 bytes;
- **right** port: **no error at all**;
- the by-path → tty mapping **did not change**; device paths were the same;
- the owner confirmed both panels resumed the moving bar.

The firmware also watches a host SLEEP# pin and sleeps the panel when the host sleeps (source). The
one write timeout is consistent with its blocking wake fade.

**Conclusion.** Recovery needs nothing special: treat a write timeout as "close, reopen by by-path,
wake with a query, resend the full frame". Don't assume the tty name; resolve by-path again on each reopen.
**Confidence: medium** (one suspend cycle; kernel log unreadable without root).

## 4. Resource cost

**What I did.** Ran [`13_load_runner.py`](../../probes/13_load_runner.py): each scenario as a child process,
with 8 s to settle and then 60 s of 1 Hz samples, bracketed by idle baselines. Metrics, all without root
(RAPL and powertop were skipped at the owner's choice):
- process CPU as % of one core;
- **wakeups/s**: voluntary context switches summed over all threads of the process tree;
- **package power**: the amdgpu `PPT` sensor (APU socket power);
- fans and temperatures: `cros_ec` fan1/fan2 and k10temp Tctl.

Senders: [`11_sender.py`](../../probes/11_sender.py) (render thread → one-slot "latest frame" mailbox →
one writer thread per module with a 0.5 s write timeout). The old app was reproduced with **its own code**:
its `Deck` engine and `LedMatrix` class, and its HTTP server plus a poller copying its UI's request pattern,
through [`12_oldapp.py`](../../probes/12_oldapp.py). The only changes were a 1 s write timeout and brightness 51.

> The first run's wakeup numbers counted only each process's main thread (a psutil limitation), so
> they were re-measured with a per-thread count ([`13_load_rerun_thread_wakeups.json`](data/13_load_rerun_thread_wakeups.json)).
> CPU, power, fan and temperature numbers from both runs are valid ([`13_load.json`](data/13_load.json)).

| scenario | proc CPU % (of one core) | wakeups/s | PPT W | fan1 / fan2 rpm | Tctl °C | delivered |
|---|---|---|---|---|---|---|
| idle (before / after) | – | – | 14.1 / 14.0 | 2327 / 2247, 2371 / 2289 | 54.3 / 53.9 | – |
| ours, full frames, 20 fps target, moving bar | 0.84 (rerun 0.68) | 139 | 13.8 | 2339 / 2269 | 53.8 | 5.9 fps, 0 timeouts |
| ours, full frames, 10 fps target | 0.69 | (not rerun) | 12.9 | 2241 / 2178 | 52.7 | 5.9 fps |
| ours, changed-only, static image | 0.50 (0.53) | 100 | 14.0 | 2106 / 2139 | 53.7 | 0.18 commands/s (2 keepalives) |
| ours, changed-only, moving bar | 0.68 | (not rerun) | 14.5 | 2299 / 2289 | 54.3 | 5.9 fps (bar changes all 9 columns) |
| ours, changed-only, upstream `fireflies` | 0.76 (1.02) | 139 | 14.4 | 2387 / 2290 | 54.3 | 9.7–10.3 fps, device saturated (59 commands/s) |
| **old engine**, no UI | 0.56 (0.58) | 71 | 14.3 | 2388 / 2289 | 54.2 | (sequential L→R; about 2.9 fps per module, inferred) |
| **old engine + its UI request pattern** | 3.29 (3.47) | 159 | 14.8 | 2398 / 2289 | 54.2 | poller adds 1.65 %, 39 wakeups/s; 18.8 req/s, 3.1 KB each |
| trivial app window (§6), 2 canvases at 20 fps | 7.8 (peak 24.8) | **922** | 12.2 | 2043 / 2115 | 51.9 | – |
| **old app's real UI in a Chromium app window** | **30.8** (peak 42.4) | **2,480** | **16.6** | **2,600 / 2,451** (steady, 3 min) | **56.7** | – |

**Conclusion.**
- Driving the panels is cheap whichever way it's done: under 1 % of one core, and no change in power, fans or
  temperature that stands out from idle noise (±1 W, ±150 rpm). That includes the **old engine itself**.
- What reproduced a fan reaction was the **old app's browser UI**: a sustained 30 % of a core and about 2,400 wakeups/s,
  **+2.3 W package power, fans one step higher (+250–300 rpm, held for 3 minutes), Tctl +2.5 °C**. Its JS polls `/api/frame`
  every 50 ms (`setTimeout(loop, 50)`); each poll makes the Python server build a full JSON snapshot (both frames plus
  library/groups/scenes) and the page re-render. It never stops while the window is open, and the engine
  runs on after the window closes (confirmed by the owner).
- I **did not reproduce** a dramatic spin-up or the hang within a few minutes. My best explanation for "fans until
  killed" is this UI load running for hours (with catalogue thumbnail animations on top, not tested), but that is
  not proven.
- My own static case still costs 100 wakeups/s, because it renders 20 times a second even when nothing changes.
  The real engine should sleep when the scene is static.

**Confidence:** high for process CPU and wakeups; medium for power and fans (desktop noise; 60 s windows are short
for thermal equilibrium).

## 5. Discrete GPU

**What I did.** Read the PCI runtime-PM state from sysfs (`/sys/bus/pci/devices/0000:c2:00.0/power/*`) and
`/proc/driver/nvidia/gpus/*/power`, before and after each Chromium window. Listed `/dev/dri` and `/dev/nvidia*`
handles held by the browser processes. **`nvidia-smi` was not used.**

**Measured.**
- RTX 5070 at `0000:c2:00.0`: `runtime_status=active`, `power_state=D0`, **`runtime_suspended_time=0`** after
  about 16.6 h of uptime. It has never runtime-suspended since boot.
- The driver reports `Runtime D3 status: Disabled by default`, although `DynamicPowerManagement: 3`, and
  `S0ix Power Management: Disabled`.
- No process I can inspect (my user's) holds `/dev/nvidia*` open. All three connected displays (eDP-1, DP-11, DP-12)
  are on the AMD iGPU (`card1`).
- Both Chromium app windows (trivial, and old UI) opened **only `/dev/dri/renderD128` (AMD)**, never the NVIDIA
  node `renderD129` or `/dev/nvidia*`.

**Conclusion.** On this configuration the dGPU is **always on** regardless of Framelight, so a Chromium window
can't wake it, and it doesn't use it (it renders on the iGPU). Whether a window *would* wake a runtime-suspended
dGPU on a machine where RTD3 works can't be tested here. The idle dGPU is probably a real battery cost for this
laptop, but that's outside Framelight's scope. **Confidence:** high for "Chromium uses the iGPU only"; cannot determine
the wake question.

## 6. App window

**What I did.** Checked native, Flatpak and Snap browsers. Ran [`16_window.py`](../../probes/16_window.py):
`chromium-browser --app=<page> --user-data-dir=<own profile>`, 10 s settle, 60 s sample of the whole process tree;
the owner then closed the window with its ✕ and the probe waited for every process to exit. The page was
[`two_canvases.html`](../../probes/assets/two_canvases.html) (two 9×34 canvases redrawn at 20 fps). The old app's
real UI was tested the same way.

**Measured.**
- Installed: **Chromium 158.0.8127.107** (Fedora RPM, `/usr/bin/chromium-browser`, Wayland via the default
  `--ozone-platform-hint=auto`) and Firefox 161. **No Flatpak or Snap browsers.**
- App mode with its own `--user-data-dir` works, and starts a **separate browser instance** (not a tab in the owner's running Chromium).
- Trivial window: **11 processes**, **1,062 MB RSS**, **7.8 % of one core** (peak 24.8 %), **about 920 wakeups/s**.
  With the window closed the cost is zero (no process). Power and fans did not rise measurably (12.2 W, inside idle noise).
- Old UI window: 11 processes, 1,217 MB RSS, 30.8 % of a core, about 2,480 wakeups/s (§4).
- **On close, every browser process exited**: within 15.1 s for the trivial window and 10.8 s for the old UI. Both are
  upper bounds, since they include the time the owner took to click.

**Conclusion.** A Chromium app window is viable and does exit when closed, as long as it has its own profile
directory. Even a trivial 20 fps preview costs about 10× the CPU of the whole sender. The UI should be opened on
demand, push changes rather than poll, update previews at no more than the rate frames really change,
and stop when hidden.
**Fallback without Chromium:** open the UI in the default browser with `xdg-open` (Firefox has no app mode). The
backend must never depend on the window's lifetime. **Confidence: high.**

## 7. Tray on KDE Wayland

**What I did.** Wrote one probe per option, each with the same icon and the same menu (a disabled title, "Say
hello", "Quit"). The owner confirmed each by eye, and each probe logged the clicks
([`17-19_tray.txt`](data/17-19_tray.txt)). `org.kde.StatusNotifierWatcher` is on the session bus.

| option | probe | system packages (Fedora 45) | pip weight | worked? | import | CPU for the whole session | peak RSS |
|---|---|---|---|---|---|---|---|
| A. pystray, AppIndicator backend | [`17_tray_pystray.py`](../../probes/17_tray_pystray.py) | python3-gobject, gtk3 (22.8 MB), libappindicator-gtk3 (+ libdbusmenu-gtk3), Pillow (python3-pillow); venv needs `--system-site-packages` (pip-building PyGObject needs gobject-introspection-devel, cairo-gobject-devel, compiler) | pystray 0.26 MB + python-xlib 1.7 MB | **yes**: icon, menu, both clicks, Quit | 0.10 s | 0.144 s | 58.5 MB |
| B. direct StatusNotifierItem + dbusmenu over D-Bus (dbus-fast) | [`18_tray_sni.py`](../../probes/18_tray_sni.py) | **none** | dbus-fast 3.0 MB (optional C speed-ups, has a pure-Python fallback) | **yes**: icon, menu, both clicks, Quit | 0.01 s | **0.055 s** | **27.4 MB** |
| C. Qt QSystemTrayIcon (PySide6) | [`19_tray_qt.py`](../../probes/19_tray_qt.py) | python3-pyside6 (54.8 MB) + qt6-qtbase (13.9 MB); pip PySide6 is far larger | – | **yes**: icon, menu, both clicks, Quit | 0.08 s | 0.139 s | 79.2 MB |

All three were already installed system-wide on this machine, which is not guaranteed on others.

**Recommendation: B on Linux** (no system packages, the smallest and lightest, and its D-Bus connection also gives
single-instance handling, §8). Keep the tray behind a small interface so Windows can use pystray's
win32 backend (ctypes, no extra packages) later. Cost of B: about 200 lines of SNI and dbusmenu code that we own.
**Confidence: high** for KDE Plasma 6 Wayland; untested on GNOME, which needs the AppIndicator extension for any SNI tray.

## 8. Background lifecycle (written recommendation)

**Facts checked.** Plasma 6 here runs a systemd-managed session: `graphical-session.target`,
`plasma-workspace.target` and `xdg-desktop-autostart.target` are active. **XDG autostart entries are already
run as systemd user units** (`app-<name>@autostart.service`, via `systemd-xdg-autostart-generator`).

**Recommendation.**
- **Start at login: an XDG autostart entry** (`~/.config/autostart/framelight.desktop`). It's the
  standard, cross-desktop and user-visible choice (KDE's Autostart settings list it, so users can turn it off
  from the GUI), it starts inside the graphical session where the tray watcher and D-Bus exist, and on Plasma
  it runs under systemd anyway. A hand-written `systemd --user` service with `PartOf=graphical-session.target`
  would work on Plasma but is invisible in the GUI and needs extra care with session environment and
  ordering. It's not worth it for v1. Windows later: a Startup-folder shortcut or `Run` registry key.
- **Single instance:** own a well-known D-Bus name (e.g. `io.github.<owner>.Framelight`) with
  `DO_NOT_QUEUE`. A second launch fails to get the name, calls `ShowUI()` on the first instance and exits.
  Back this with an `fcntl.flock` on `$XDG_RUNTIME_DIR/framelight.lock` for non-D-Bus cases. Don't kill or
  "restart" an older instance (the old app did).
- **Lifecycle rules** that follow from §2–§6: the tray Quit (and SIGTERM/SIGINT) parks both panels (blank,
  then sleep) before exiting. Closing the UI window never stops or starts anything. On suspend nothing
  special is needed (§3).

**Confidence:** medium-high (reasoned from the session layout checked above; nothing installed).

## 9. Keyboard lighting (VIA)

**What I did.** Enumerated hidraw nodes from sysfs only ([`14_hid_enum.py`](../../probes/14_hid_enum.py)). Checked
the command IDs against `qmk_hid` `src/via.rs`, `src/raw_hid.rs` and `src/lib.rs`. With the owner told
before each step, [`15_via_keyboard.py`](../../probes/15_via_keyboard.py) read the protocol version and RGB Matrix
values, then changed one value at a time for 4 s, read it back and restored it. The probe can build only
commands 0x01, 0x07 and 0x08; save (0x09), EEPROM reset (0x0A) and bootloader jump (0x0B) are refused.

**Protocol (from qmk_hid source).** Raw HID usage page `0xFF60` on USB interface 1; 32-byte reports; byte 0 of
a reply echoes the command (0xFF = unhandled). `0x01` GetProtocolVersion; `0x07` CustomSetValue /
`0x08` CustomGetValue with **channel 3 = RGB Matrix**; value IDs **1 brightness (0–255), 2 effect, 3 effect
speed (0–255), 4 colour (hue, saturation)**. (The `qmk_hid` CLI takes brightness as a percentage and converts it.)

**Measured.**
- Keyboard **`32ac:0012`**, bcdDevice 0x0031. Interfaces: 0 keyboard, **1 raw HID `0xFF60` → `/dev/hidraw4`**,
  2 consumer and system keys, 3 QMK console `0xFF31`. My user can read and write it **only because**
  `50-framework-qmk.rules` (uaccess) is installed.
- Standard QMK framing (a 33-byte write: report ID 0 + 32 bytes) works. VIA protocol **0x000C**.
- Original values: brightness **124**, effect **2**, speed **135**, colour **hue 187, sat 242**.

| test | set → read back | restored | ack time | seen by owner |
|---|---|---|---|---|
| brightness 124 → 84 | **83** | first restore read 123; set 125 → **124** ✔ | 4.0 ms | – |
| effect 2 → 1 | 1 | 2 ✔ | 1.8 ms | no visible change (effect 2 = alphas/mods, looks solid) |
| speed 135 → 199 | 199 | 135 ✔ | 7.8 ms | n/a (static effect) |
| colour hue 187 → 211 | 211, sat 242 | 187/242 ✔ | 7.7 ms | **yes, shifted and came back** |

Final read-back equals the original values. Nothing was saved.

- **Brightness doesn't round-trip:** set *v* reads back *v − 1* for the values tried (84→83, 124→123, 125→124).
  A naive "write back what you read" drifts darker by 1 every time. Restore by setting until the read-back matches.
- **Generations:** neither official repo mentions keyboard generations. `qmk_hid`'s Python lists PIDs
  `0x12, 0x13, 0x14, 0x18, 0x19, 0x30`. **`0x0030` is a newer "Copilot" keyboard firmware** introduced with the
  Ryzen AI 300 Framework 16 (commit message). This keyboard reports `0x0012`, so it isn't on that firmware, and the installed
  udev rule doesn't cover `0x0030`. I could not confirm from these repos whether this keyboard is "second generation", or what
  differs. The RGB Matrix channel answering shows it has RGB lighting.

**Confidence:** high for the protocol, the values and restore; low for the generation question.

## 10. Upstream animations

**What I did.** Ran [`10_catalogue.py`](../../probes/10_catalogue.py) under the **system Python in isolated,
no-site mode** (`python3 -I -S -B`, so only the standard library is importable), with `HOME` set to a scratch
folder. An audit hook **blocked** subprocesses, sockets, `os.system` and file writes, and recorded who tried them. Each
animation got 20 warm-up steps and 200 timed steps at dt = 0.05 s
([`10_catalogue.json`](data/10_catalogue.json), [`10_catalogue_device_fit.txt`](data/10_catalogue_device_fit.txt)).

**Measured.**
- **905 animations, all import and run with the standard library only, 0 failures.** Import takes 74 ms. No
  non-stdlib module was loaded (`serial` is only used by the old app's hardware layer).
- **Step cost:** median **15 µs**, p90 56 µs, p99 132 µs, worst mean 222 µs (`rings`), worst single step
  1.43 ms (`plasma`). One step of the whole catalogue takes about 22 ms on this machine, so cost is negligible.
- **Beyond pure computation**, only three:
  - `sound-bar` captures audio by spawning `pactl`, then `parec`, `pw-record` or `ffmpeg` (external programs, not
    Python packages);
  - `battery-bar` reads `/sys/class/power_supply`;
  - `cpu-pulse` reads `/proc/loadavg`.
  The audit also blamed `chess-clock`, but run alone it is pure: `sound-bar`'s background thread was retrying. The
  95 "music" animations are **not** audio-reactive (formula variants with a BPM).
- **Types (`kind`):** utility 103, sketch 102, ambient 100, puzzle 96, weather 95, music 95, status 95, game 94,
  loop 93, omarchy 28, plus 1 each windows/linux/arch/mac (OS logos).
- **Generated look-alike families:** 725 of 905 come from generators; 180 are hand-written.
  - `formula` (pack/pack2/omarchy `SPECS`): **386**. ambient, weather, music and status each have about 19–20
    drawing modes × 5 parameter variants.
  - `sketch_pack`: 100 (10 tools × 10).
  - `puzzle`: 96 (8 families × 12).
  - `utility_pack`: 80 (families of 8).
  - `game_pack`: 63 (families of 9).
- **How much changes:** 210 animations changed **no** pixel in 10 s (sketches waiting for input, clocks
  and utilities that change rarely). Mean changed columns per frame: median 1, mean 2.4.
- **Device fit** with changed-columns-only sending (device ceiling about 59 commands/s per module): **567/905 (63 %) can
  play at a full 20 fps, 723 (80 %) at 10 fps, all at 5 fps.** Full-frame sending fits only at 5 fps.
- **Flash heuristic** (frame-to-frame jumps in mean brightness > 64/255 in 10 s): 2 animations reach ≥ 3 per second,
  `mu-smoky-refrain` (34) and `mu-major-refrain` (31). A few more sit at about 1 per second (`mu-brass/slow/bright-refrain`,
  10–12). This is a crude screen, not a photosensitivity assessment.

**Conclusion.** The canvas and animations can be lifted as-is (pure stdlib; per-step cost is irrelevant). Exclude
or review `sound-bar` (external capture tools) and anything the flash screen flags. Because about 80 % of the
catalogue is generated variants, the UI should group by family rather than list 905 flat entries.
**Confidence: high.**

---

## Surprises

1. **Both LED Matrix modules have the same USB serial number**, so `/dev/serial/by-id` shows one of two.
2. **20 fps is impossible on firmware 0.2.0**: every command costs about 17 ms because the firmware rewrites the whole LED
   driver after each one, so full greyscale frames top out at **5.9 fps**.
3. **Concatenating commands in one write silently drops all but the first**; padding each to 64 bytes fixes it.
4. **Sleep and wake are blocking 1–5 s fades**, and a frame sent to a sleeping panel can vanish.
5. **The panels go dark by themselves 60 s after the last command.**
6. **The kernel quietly queues about 16 frames** of non-blocking writes, and `out_waiting` always reads 0.
7. **The old app's engine is cheap; its UI is not**: 30 % of a core and about 2,400 wakeups/s from polling every 50 ms.
8. **The RTX 5070 never runtime-suspends** on this install ("Runtime D3 disabled by default").
9. **VIA brightness reads back as set − 1**, so naive restores drift darker.
10. Only 1 of 905 animations needs anything external, and the 95 "music" ones aren't audio-reactive.

## Could not determine

- **Unplugging a module while it's being written to** (only suspend was tested). `sudo` would allow a
  software unbind (`echo <port> | sudo tee /sys/bus/usb/drivers/usb/unbind`), which wasn't attempted.
- **Kernel log around suspend**: the journal isn't readable without root (`sudo journalctl -k -b`).
- **RAPL energy and powertop wakeups**: skipped at the owner's choice. PPT and per-thread context switches were used instead.
- **Long-run thermal behaviour** (tens of minutes or hours), and whether the old app's hang reproduces. Not reproduced in minutes.
- **Whether Chromium would wake a runtime-suspended dGPU**: the dGPU never suspends on this system, and the reason
  RTD3 is disabled would need root or NVIDIA documentation.
- **Keyboard "generation" and differences from first-gen**: not described in the two official repos. Framework's
  `qmk_firmware` fork would be the next place to look.
- **GNOME, other desktops and X11 tray behaviour**, and **Windows** (not tested).
- **Upload throughput on other firmware versions** (only 0.2.0 tested).

## Recommendations for the build plan

**USB write strategy**
- One writer thread per module, fed by a **one-slot "latest frame" mailbox**: stale frames are overwritten,
  never queued. Use blocking writes with a **0.5 s write timeout**; never non-blocking writes, which queue silently.
- **Send only changed columns + one Flush**, and nothing at all when a frame is unchanged. Consider DrawBW (1 command)
  for frames that are pure black/white. Never concatenate unpadded commands; padding gains nothing over separate writes.
- Wake before drawing: after open, resume, or any timeout, send a query, read it with a long timeout (≥ 6 s),
  then send a **full** frame.
- **Keepalive** (e.g. a Flush) every 30 s while showing a static image, because of the 60 s auto-sleep.
- On a timeout: close, re-resolve by-path, reopen, wake, full frame. Back off if the port is missing.
- Address modules by **by-path**; store the left/right mapping and let the user swap it; never rely on by-id.
- On exit, Quit or signal: blank, then Sleep, each with timeouts, ignoring repeated signals during cleanup.

**Frame rate default**
- **Render at 10 fps by default** (5 fps cap for full-frame-heavy animations), and let the sender drop
  frames naturally. 20 fps rendering only helps the ~63 % of animations whose changes fit, and the device delivers
  at most 5.9 full frames/s. Show the delivered rate in the UI rather than promising a number.
- **Don't run the render loop when the scene is static.**

**Tray library:** direct **StatusNotifierItem + dbusmenu over `dbus-fast`** on Linux. Keep the tray behind an
interface, with pystray's win32 backend for Windows later.

**Window host:** **Chromium/Chrome `--app` with a Framelight-owned `--user-data-dir`**, opened only on request;
**fallback `xdg-open` to the default browser**. The UI pushes state (SSE or WebSocket) instead of polling, throttles previews
to what has actually changed, pauses when hidden, and its lifetime never controls the engine.

**Autostart:** **XDG autostart `.desktop` entry**. Single instance via a **D-Bus well-known name** (second launch
→ `ShowUI()` on the first), with a `flock` in `$XDG_RUNTIME_DIR` as a fallback.

**udev rules to ship** (user installs with sudo; this machine already has equivalents):
```
# LED Matrix (CDC-ACM). Needed unless the user is in 'dialout'; Fedora users usually aren't.
SUBSYSTEMS=="usb", ATTRS{idVendor}=="32ac", ATTRS{idProduct}=="0020", TAG+="uaccess"
# QMK keyboards and macropad/numpad raw HID (v1.1): include 0030 (newer keyboard firmware)
KERNEL=="hidraw*", SUBSYSTEMS=="usb", ATTRS{idVendor}=="32ac", ATTRS{idProduct}=="0012|0013|0014|0018|0019|0030", TAG+="uaccess"
```

**Packages:** Python `pyserial` and `dbus-fast` only; the keyboard needs nothing (plain `/dev/hidraw` with `os`
and `select`). **No system packages** are required for v1 on Fedora KDE beyond an optional Chromium.

**Animations:** import the upstream canvas and packs unchanged (credit, MIT). Drop or review `sound-bar` and
whatever the flash screen flags (`mu-smoky-refrain`, `mu-major-refrain`, and review the ~1/s group). Group the UI by family.

**Keyboard (v1.1):** read, set and never save; when restoring brightness, verify by read-back. Allowlist commands
0x01, 0x07 and 0x08 only.
