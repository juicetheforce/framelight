"""Resource sampler used by the load probes (not a probe itself).

Samples once per second, without root:
  * process CPU % of one core (user+system, the process and its children);
  * voluntary context switches per second, summed over every thread: a
    wakeup proxy, since powertop/RAPL were not used (they need root);
  * package power: amdgpu hwmon 'PPT' (APU socket power), watts;
  * fan speeds: cros_ec hwmon fan1/fan2, rpm;
  * temperatures: k10temp Tctl and cros_ec 'apu'/'cpu' sensors, deg C;
  * system-wide CPU % (all cores averaged), to show background noise.
Hwmon devices are found by name, because hwmonN numbering can change.
"""

from __future__ import annotations

import glob
import os
import statistics as st
import time

import psutil


def _hwmon(name: str) -> str | None:
    for h in glob.glob("/sys/class/hwmon/hwmon*"):
        try:
            if open(f"{h}/name").read().strip() == name:
                return h
        except OSError:
            pass
    return None


def _read_int(path: str) -> int | None:
    try:
        return int(open(path).read().strip())
    except (OSError, ValueError):
        return None


AMDGPU, CROS, K10 = _hwmon("amdgpu"), _hwmon("cros_ec"), _hwmon("k10temp")


def _cros_temp(label: str) -> float | None:
    if not CROS:
        return None
    for f in glob.glob(f"{CROS}/temp*_label"):
        if open(f).read().strip().startswith(label):
            v = _read_int(f.replace("_label", "_input"))
            return v / 1000 if v is not None else None
    return None


def system_sample() -> dict:
    ppt = _read_int(f"{AMDGPU}/power1_input") if AMDGPU else None
    return {
        "ppt_w": ppt / 1e6 if ppt is not None else None,
        "fan1_rpm": _read_int(f"{CROS}/fan1_input") if CROS else None,
        "fan2_rpm": _read_int(f"{CROS}/fan2_input") if CROS else None,
        "tctl_c": (_read_int(f"{K10}/temp1_input") or 0) / 1000 if K10 else None,
        "apu_c": _cros_temp("apu"),
        "cpu_c": _cros_temp("cpu"),
    }


def _procs(pids):
    out = []
    for pid in pids:
        try:
            p = psutil.Process(pid)
            out.append(p)
            out.extend(p.children(recursive=True))
        except psutil.NoSuchProcess:
            pass
    return out


def _thread_vol_ctx(pid: int) -> int:
    """Voluntary context switches summed over ALL threads. psutil's
    num_ctx_switches() reads /proc/<pid>/status, which on Linux counts only
    the main thread, so it misses worker threads."""
    total = 0
    for st_path in glob.glob(f"/proc/{pid}/task/*/status"):
        try:
            for line in open(st_path):
                if line.startswith("voluntary_ctxt_switches"):
                    total += int(line.split()[1])
        except OSError:
            pass
    return total


def _totals(procs):
    cpu = ctx = 0.0
    for p in procs:
        try:
            t = p.cpu_times()
            cpu += t.user + t.system + t.children_user + t.children_system
            ctx += _thread_vol_ctx(p.pid)
        except psutil.NoSuchProcess:
            pass
    return cpu, ctx


def monitor(pids, seconds: float, interval: float = 1.0) -> dict:
    """Sample `pids` (and their children) plus system sensors; return summary + raw."""
    psutil.cpu_percent(None)
    raw = []
    procs = _procs(pids)
    cpu0, ctx0 = _totals(procs)
    t_prev = time.monotonic()
    end = t_prev + seconds
    while time.monotonic() < end:
        time.sleep(interval)
        procs = _procs(pids) or procs
        cpu1, ctx1 = _totals(procs)
        now = time.monotonic()
        dt = now - t_prev
        s = system_sample()
        s["proc_cpu_pct"] = 100 * (cpu1 - cpu0) / dt if pids else None
        s["proc_wakeups_per_s"] = (ctx1 - ctx0) / dt if pids else None
        s["sys_cpu_pct"] = psutil.cpu_percent(None)
        raw.append(s)
        cpu0, ctx0, t_prev = cpu1, ctx1, now
    return {"summary": summarise(raw), "samples": raw}


def summarise(raw) -> dict:
    out = {}
    for k in raw[0] if raw else []:
        vals = [r[k] for r in raw if r[k] is not None]
        if vals:
            out[k] = {"mean": round(st.mean(vals), 2), "median": round(st.median(vals), 2),
                      "max": round(max(vals), 2)}
    return out


if __name__ == "__main__":
    import json, sys
    pid = [int(sys.argv[1])] if len(sys.argv) > 1 else []
    print(json.dumps(monitor(pid, 5)["summary"], indent=1))
    print(os.getpid())
