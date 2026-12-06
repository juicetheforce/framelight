# Framelight

Framelight is an open-source lighting controller for the input modules of the
Framework Laptop 16: the two 9×34 LED Matrix modules first, then (later) the
lighting of the QMK-based keyboard modules on their stock firmware.

The aim is a small, well-behaved background app: a plain tray menu with a
real Quit, a local web UI that opens only when you ask for it, start at login,
and a USB layer that never hangs, never floods the modules, and leaves them
dark when it stops.

## Status: discovery

There is no app yet. The current stage is measuring the real hardware
(USB write behaviour, idle and suspend behaviour, CPU and power cost,
tray and window options) before writing a build plan.

- Probes (small scripts, one question each): [`probes/`](probes/)
- Raw results: [`docs/discovery/data/`](docs/discovery/data/)
- Write-up: [`docs/discovery/FINDINGS.md`](docs/discovery/FINDINGS.md)

The probes talk to real hardware. Read a probe's docstring before running
it. They need Python 3 with `pyserial` and `psutil` in a local `.venv`.

## Animations: credit

The animations Framelight will offer come from
[Neotech3000/led-matrix](https://github.com/Neotech3000/led-matrix)
(about 900 animations and the 9×34 canvas they draw on), used under its MIT
licence. Framelight replaces that project's engine, USB layer, process
lifecycle and UI, and reuses only the animations and canvas, with credit.
The protocol details come from Framework's own
[inputmodule-rs](https://github.com/FrameworkComputer/inputmodule-rs) and
[qmk_hid](https://github.com/FrameworkComputer/qmk_hid).

## Not an official Framework product

Framelight is an independent community project. It is not made, endorsed or
supported by Framework Computer Inc. "Framework" and "Framework Laptop" are
their trademarks, used here only to say which hardware this works with.

## Licence

MIT, see [LICENSE](LICENSE).
