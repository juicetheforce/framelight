#!/usr/bin/env bash
# Records OS, kernel, session, Python, Framework USB devices, serial/hid nodes,
# installed udev rules for 32ac, port 43173 and stray matrix_deck processes.
# Output is redacted: username, hostname and USB serial numbers are removed.
set -u
red() { sed -e "s/$(id -un)/<user>/g" -e "s/$(hostname -s)/<host>/g" -e 's/FRA[A-Z0-9]\{10,\}/<serial>/g'; }
{
echo "date: $(date -I)"
grep -E '^(NAME|VERSION)=' /etc/os-release
echo "kernel: $(uname -r)"
echo "session: ${XDG_SESSION_TYPE:-?} desktop: ${XDG_CURRENT_DESKTOP:-?}"
echo "plasma: $(plasmashell --version 2>/dev/null)"
echo "python: $(python3 --version)"
echo "secureboot: $(mokutil --sb-state 2>/dev/null || echo 'mokutil unavailable')"
echo "nvidia driver: $(cat /sys/module/nvidia/version 2>/dev/null || echo none)"
echo; echo "## lsusb -d 32ac:"; lsusb -d 32ac:
echo; echo "## sysfs (port, pid, bcdDevice, product, runtime pm)"
for d in /sys/bus/usb/devices/*; do
  [ -f "$d/idVendor" ] && [ "$(cat $d/idVendor)" = 32ac ] || continue
  echo "$(basename $d) pid=$(cat $d/idProduct) bcd=$(cat $d/bcdDevice) product='$(cat $d/product)' power/control=$(cat $d/power/control) status=$(cat $d/power/runtime_status)"
done
echo; echo "## /dev/serial"; ls -l /dev/serial/by-id/ /dev/serial/by-path/ 2>&1 | grep -- '->'
echo; echo "## tty perms"; ls -l /dev/ttyACM* 2>&1; echo "user groups: $(id -Gn)"
echo; echo "## udev rules mentioning 32ac"; grep -l 32ac /etc/udev/rules.d/* /usr/lib/udev/rules.d/* 2>/dev/null | while read f; do echo "--- $f"; cat "$f"; done
echo; echo "## port 43173"; ss -ltn | grep -q ':43173 ' && echo LISTENING || echo "not listening"
echo "## matrix_deck processes"; ps -eo comm,args | grep -E '[m]atrix_deck' | grep -v probes || echo none
} 2>&1 | red
