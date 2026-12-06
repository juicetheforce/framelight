"""Resource cost of LED Matrix send strategies vs idle vs the upstream app.

Runs each scenario as a child process, lets it settle 8 s, samples it for
60 s with _monitor (process CPU %, voluntary context switches/s as a
wakeup proxy, package power PPT, fans, temperatures), then stops it with
SIGTERM (children park the panels). Idle baselines bracket the run.
Writes docs/discovery/data/13_load.json (summaries + per-second samples).
Background desktop activity is NOT controlled: compare process columns
directly; treat system power/fan deltas below ~1 W / ~100 rpm as noise.
"""
import json, os, signal, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from _monitor import monitor

PY = sys.executable
SCR = os.environ.get("FL_SCRATCH_HOME", "/tmp")
SETTLE, SAMPLE = 8, 60
OUT = os.path.join(HERE, "..", "docs", "discovery", "data", "13_load.json")

S = lambda *args: [PY, os.path.join(HERE, "11_sender.py"), *args, "--seconds", str(SETTLE + SAMPLE + 30)]
SCEN = [
    ("idle_before", None),
    ("ours_full_20fps_bar", S("--mode", "full", "--fps", "20", "--anim", "bar")),
    ("ours_full_10fps_bar", S("--mode", "full", "--fps", "10", "--anim", "bar")),
    ("ours_changed_20fps_static", S("--mode", "changed", "--fps", "20", "--anim", "static")),
    ("ours_changed_20fps_bar", S("--mode", "changed", "--fps", "20", "--anim", "bar")),
    ("ours_changed_20fps_fireflies", S("--mode", "changed", "--fps", "20", "--anim", "fireflies")),
    ("old_engine_no_ui", "old"),
    ("old_engine_with_ui_polling", "old+poll"),
    ("idle_after", None),
]

def stop(p):
    if p and p.poll() is None:
        p.send_signal(signal.SIGTERM)
        try:
            return p.communicate(timeout=20)[0]
        except subprocess.TimeoutExpired:
            p.kill(); return p.communicate()[0]
    return p.communicate()[0] if p else ""

results = {}
only = sys.argv[1:]
for name, spec in SCEN:
    if only and name not in only:
        continue
    print(f"== {name}", flush=True)
    env = dict(os.environ, HOME=SCR)
    procs, pids, poll_pid = [], [], None
    if spec is None:
        pass
    elif spec in ("old", "old+poll"):
        p = subprocess.Popen([PY, os.path.join(HERE, "12_oldapp.py"), "run", "--seconds", str(SETTLE + SAMPLE + 30)]
                             + (["--serve"] if spec == "old+poll" else []), env=env, stdout=subprocess.PIPE, text=True)
        procs.append(p); pids.append(p.pid)
        if spec == "old+poll":
            port = json.loads(p.stdout.readline())["port"]
            q = subprocess.Popen([PY, os.path.join(HERE, "12_oldapp.py"), "poll", str(port), "--seconds", str(SETTLE + SAMPLE + 30)],
                                 stdout=subprocess.PIPE, text=True)
            procs.append(q); poll_pid = q.pid
    else:
        p = subprocess.Popen(spec, env=env, stdout=subprocess.PIPE, text=True)
        procs.append(p); pids.append(p.pid)
    time.sleep(SETTLE if procs else 2)
    r = {"main": monitor(pids, SAMPLE)}
    if poll_pid:
        # second, shorter sample of the poller alone (UI network pattern, no DOM work)
        r["ui_poller_only"] = monitor([poll_pid], 15)["summary"]
    outs = [stop(p) for p in reversed(procs)]
    r["child_output"] = [o.strip()[-600:] for o in outs if o]
    results[name] = r
    print(json.dumps({k: v.get("mean") for k, v in r["main"]["summary"].items()}), flush=True)
    time.sleep(4)
os.makedirs(os.path.dirname(OUT), exist_ok=True)
path = OUT if not only else OUT.replace(".json", "_" + "_".join(only) + ".json")
json.dump(results, open(path, "w"), indent=0)
print("wrote", os.path.relpath(path))
