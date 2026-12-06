"""How does the firmware split a byte stream into commands?

The firmware does one 64-byte read per main-loop pass and parses only the
command at the start of that buffer. This probe counts 32-byte replies to N
Version queries sent four ways, on one module, without lighting anything:
  A: N separate writes, back to back
  B: N separate writes, 5 ms apart
  C: one write, commands concatenated (3 bytes each)
  D: one write, each command zero-padded to 64 bytes
Replies == N means no command was lost.
"""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(__file__))
from _matrix import SafeMatrices, cmd, query, short, CMD_VERSION

N = 10
PAD = 64

def count(s, wait=1.5):
    s.timeout = wait
    data = s.read(32 * N * 2)
    return len(data) // 32, len(data) % 32

target = sys.argv[1] if len(sys.argv) > 1 else "3.3"
with SafeMatrices() as m:
    path, s = next((p, s) for p, s in m.ports.items() if short(p).startswith(f"0:{target}:"))
    s.timeout = 8.0
    query(s, CMD_VERSION)  # wake (blocking fade) before measuring
    v = cmd(CMD_VERSION)
    out = {"port": short(path), "N": N}
    for name, fn in [
        ("A_separate_b2b", lambda: [s.write(v) for _ in range(N)]),
        ("B_separate_5ms", lambda: [(s.write(v), time.sleep(0.005)) for _ in range(N)]),
        ("C_concatenated", lambda: s.write(v * N)),
        ("D_padded64", lambda: s.write(v.ljust(PAD, b"\0") * N)),
    ]:
        for trial in range(3):
            s.reset_input_buffer()
            fn(); s.flush()
            replies, stray = count(s)
            out.setdefault(name, []).append(replies)
            time.sleep(0.2)
    print(json.dumps(out))
