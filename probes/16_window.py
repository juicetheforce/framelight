"""Cost of a Chromium app-mode window, and whether the browser exits on close.

  16_window.py start   launches `chromium-browser --app=<page>` with its own
                       --user-data-dir (so it is a separate browser instance,
                       not a tab in the user's running Chromium), page =
                       probes/assets/two_canvases.html (two 9x34 canvases at
                       20 fps). Settles 10 s, samples the browser's whole
                       process tree for 60 s with _monitor, records which
                       GPU device nodes the tree has open, and the NVIDIA
                       GPU's PCI runtime-PM status before and after (sysfs,
                       not nvidia-smi). Leaves the window open; state saved
                       to $TMPDIR/framelight-window.json.
  16_window.py start <url> [WxH]
                       same, but for any page (used for the upstream app's
                       own UI served by 12_oldapp.py run --serve)
  16_window.py exit [timeout_s]
                       after the user closes the window with its own close
                       button: polls until every process of that tree is
                       gone (or the timeout), reporting what survived.
                       Anything left is then terminated.
"""
import glob, json, os, signal, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import psutil
from _monitor import monitor

TMP = os.environ.get("TMPDIR", "/tmp")
STATE = os.path.join(TMP, "framelight-window.json")
PROFILE = os.path.join(TMP, "framelight-chromium-profile")
PAGE = "file://" + os.path.join(HERE, "assets", "two_canvases.html")


def nvidia_pm():
    for d in glob.glob("/sys/bus/pci/devices/*"):
        try:
            if open(f"{d}/vendor").read().strip() == "0x10de" and open(f"{d}/class").read().startswith("0x03"):
                rd = lambda f: open(f"{d}/power/{f}").read().strip()
                return {"runtime_status": rd("runtime_status"), "runtime_active_ms": int(rd("runtime_active_time")),
                        "runtime_suspended_ms": int(rd("runtime_suspended_time"))}
        except OSError:
            pass
    return None


def tree(pid):
    try:
        p = psutil.Process(pid); return [p] + p.children(recursive=True)
    except psutil.NoSuchProcess:
        return []


def gpu_nodes(procs):
    found = set()
    for p in procs:
        try:
            for f in os.listdir(f"/proc/{p.pid}/fd"):
                t = os.readlink(f"/proc/{p.pid}/fd/{f}")
                if t.startswith("/dev/dri/") or t.startswith("/dev/nvidia"):
                    found.add(t)
        except OSError:
            pass
    return sorted(found)


if sys.argv[1] == "start":
    page = sys.argv[2] if len(sys.argv) > 2 else PAGE
    size = sys.argv[3] if len(sys.argv) > 3 else "420,480"
    before = nvidia_pm()
    p = subprocess.Popen(["chromium-browser", f"--app={page}", f"--user-data-dir={PROFILE}", "--no-first-run",
                          "--no-default-browser-check", f"--window-size={size}"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    time.sleep(10)
    procs = tree(p.pid)
    m = monitor([p.pid], 60)
    procs = tree(p.pid)
    out = {"launcher_pid_alive": p.poll() is None, "process_count": len(procs),
           "process_types": sorted({next((a.split("=", 1)[1] for a in pr.cmdline() if a.startswith("--type=")), "browser")
                                    for pr in procs if pr.is_running()}),
           "rss_mb_total": round(sum(pr.memory_info().rss for pr in procs if pr.is_running()) / 2**20),
           "gpu_device_nodes_open": gpu_nodes(procs), "nvidia_before": before, "nvidia_after": nvidia_pm(),
           "summary": m["summary"]}
    json.dump({"pid": p.pid, "pids": [x.pid for x in procs]}, open(STATE, "w"))
    print(json.dumps(out, indent=1))
elif sys.argv[1] == "exit":
    st = json.load(open(STATE))
    limit = float(sys.argv[2]) if len(sys.argv) > 2 else 30
    t0 = time.monotonic()
    alive = lambda: [pid for pid in st["pids"] if psutil.pid_exists(pid) and psutil.Process(pid).status() != psutil.STATUS_ZOMBIE]
    while alive() and time.monotonic() - t0 < limit:
        time.sleep(0.25)
    left = alive()
    out = {"all_exited": not left, "seconds_waited": round(time.monotonic() - t0, 2), "survivors": len(left)}
    if left:
        out["survivor_cmd"] = [" ".join(psutil.Process(x).cmdline()[:2])[:80] for x in left]
        for x in left:
            try:
                os.kill(x, signal.SIGTERM)
            except ProcessLookupError:
                pass
    out["nvidia_now"] = nvidia_pm()
    print(json.dumps(out, indent=1))
