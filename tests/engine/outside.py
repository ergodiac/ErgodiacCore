"""What a supervisor leaves in the system, seen from outside, so that any version can be judged."""

import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

PS = shutil.which("ps") or "ps"  # A test may change `PATH` later.


def children(known=()):
    """The programs that this one started and has not waited for, and their states. Not on Windows.

    `Z` is a program that has ended, and `T` one that is paused. Those that are known are left out:
    Python keeps a program of its own running once any test has used `multiprocessing`.
    """
    if sys.platform == "win32":
        return {}
    command = [PS, "-A", "-o", "pid=", "-o", "ppid=", "-o", "stat="]
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as ps:
        assert ps.stdout is not None
        rows = [line.split() for line in ps.stdout]
    return {
        int(pid): state[0]  # What follows is about its session and its priority.
        for pid, parent, state in rows
        if int(parent) == os.getpid() and int(pid) not in {ps.pid, *known}
    }


def all_gone(supervisor, known=(), seconds=0.0):
    """Say whether every bot has ended, after waiting for that if need be."""
    if sys.platform == "win32":  # Here is only the Python version, which can be asked.
        until = time.perf_counter_ns() + int(seconds * 10**9)
        return all(bot.wait_gone(until) for bot in supervisor._bots)
    until = time.monotonic() + seconds
    while (left := children(known)) and time.monotonic() < until:
        time.sleep(0.01)
    return not left


def traces():
    """The threads and children of this program, and on Linux also its open files."""
    found = {f"child {pid}" for pid in children()}
    if sys.platform != "linux":
        return found | {f"thread {thread.ident}" for thread in threading.enumerate()}
    found |= {f"thread {task.name}" for task in Path("/proc/self/task").iterdir()}
    for file in list(Path("/proc/self/fd").iterdir()):
        try:
            found.add(f"file {file.name}: {file.readlink()}")
        except FileNotFoundError:  # The one that was open for this list.
            continue
    return found


def check_nothing_left(supervisor, before):
    """Check after the end that there is no child, thread or open file that is new."""
    if sys.platform == "win32":
        assert all_gone(supervisor)
    assert not [trace for trace in traces() - before if trace.startswith("child")]
    # The system may still list a thread for a moment after its end.
    until = time.monotonic() + 2
    while (new := traces() - before) and time.monotonic() < until:
        time.sleep(0.005)
    assert not new
