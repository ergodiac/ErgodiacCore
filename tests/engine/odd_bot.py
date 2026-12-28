"""A bot with many ways to go wrong. The first argument says which. It needs only the language."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

mode = sys.argv[1]
output = os.fdopen(os.dup(1), "wb", buffering=0)


def say(data):
    output.write((json.dumps(data).encode() if isinstance(data, dict) else data) + b"\n")


def read_on():
    for _ in sys.stdin.buffer:
        pass


def child():
    code = "import time; time.sleep(60)"
    return subprocess.Popen([sys.executable, "-c", code]).pid  # It holds the output open.


def play(kind):
    """Follow the protocol, and always play the first legal action, unless the mode is odd."""
    for line in sys.stdin.buffer:
        message = json.loads(line)
        if message["type"] == "hello":
            say({"type": "ready", "name": kind})
        elif message["type"] == "act":
            if kind == "crash" and message["id"] == 2:
                sys.exit("I have lost my way")
            if kind == "slow" and message["id"] == 2:
                time.sleep(3.5 * message["time_ms"] / 1000)
            rule = message["legal"][0]
            fields = {
                name: field["options"][0] if "options" in field else field.get("min", [])
                for name, field in rule.get("fields", {}).items()
            }
            say({"type": "action", "id": message["id"], "action": {"kind": rule["kind"], **fields}})
        elif message["type"] == "end":
            return


if mode == "echo":
    for line in sys.stdin.buffer:
        output.write(line)
elif mode == "delay":
    for line in sys.stdin.buffer:
        time.sleep(float(sys.argv[2]))
        output.write(line)
elif mode == "clock":
    for _ in sys.stdin.buffer:
        time.sleep(float(sys.argv[2]))
        say(b"%d" % time.perf_counter_ns())
elif mode == "silent":
    read_on()
elif mode == "exit":
    say(b"bye")
    sys.exit(int(sys.argv[2]))
elif mode == "signal":
    say(b"bye")
    os.kill(os.getpid(), int(sys.argv[2]))
elif mode == "half":
    output.write(b"half a line")
    read_on()
elif mode == "bytes":
    say(b"\xff\x00")
    read_on()
elif mode == "flood":
    while True:
        output.write(b"x\n" * 1000)
elif mode == "flood_long":
    while True:
        output.write(b"x" * 65_536)
elif mode == "lines":
    for argument in sys.argv[2:]:
        say(b"y" * int(argument))
    read_on()
elif mode == "deaf":
    say(b"ready")
    time.sleep(60)
elif mode == "children":
    say({"pid": child()})
    read_on()
    time.sleep(60)
elif mode == "orphan":
    say({"pid": child()})
elif mode == "closes":
    os.close(1)
    output.close()
    time.sleep(60)
elif mode == "hungry":
    say(b"ready")
    sys.stdin.buffer.readline()
    eaten = [bytearray(b"x") * (50 << 20) for _ in range(40)]
    say(b"full")
elif mode == "noise":
    for _ in range(48):
        sys.stderr.write("z" * 65_536)
    sys.stderr.flush()
    say(b"done")
    read_on()
elif mode == "terminal":
    say(b"ready")
    with Path("/dev/tty").open("rb") as terminal:
        say(terminal.readline())
elif mode == "looks":
    files = (
        [str(file) for file in Path("/proc/self/fd").iterdir()] if sys.platform == "linux" else []
    )
    say({"environment": dict(os.environ), "files": files, "folder": str(Path.cwd())})
    read_on()
else:
    play(mode)
