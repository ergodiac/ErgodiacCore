"""Runs two bots from a terminal, for `test_supervisor.py`. One of them reads that terminal."""

import fcntl
import os
import select
import signal
import sys
import termios
import time
from pathlib import Path

from outside import children

from ergodiac.engine.supervisor import BotProgram, PlainLauncher, make_supervisor

SOON_NS = 20 * 10**9


def say(*words):
    os.write(1, " ".join(map(str, words)).encode() + b"\n")


def fact(bot, seconds):
    deadline = supervisor.now() + int(seconds * 10**9)
    while (found := bot.poll(deadline)) is None:
        supervisor.wait(supervisor.changes(), deadline)
    return found


def typed():
    """Read a line of the terminal.

    A Ctrl-C that comes just before `input` starts to read does not wake it, and it would wait for
    ever. So this waits in short steps, and Python looks for a Ctrl-C between them.
    """
    while not select.select([0], [], [], 0.05)[0]:
        pass
    return input()


def rest(seconds):
    """Sleep in short steps, for the same reason."""
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        time.sleep(0.05)


# Tests that run in the background, or with nohup, pass on that these are ignored.
signal.signal(signal.SIGINT, signal.default_int_handler)
signal.signal(signal.SIGHUP, signal.SIG_DFL)

# The standard input becomes the terminal of this session, as in a terminal window.
fcntl.ioctl(0, termios.TIOCSCTTY, 0)
programs = [
    BotProgram(("python", "odd_bot.py", mode), Path(__file__).parent)
    for mode in ("echo", "terminal")
]
supervisor = make_supervisor(programs, PlainLauncher())
echo, terminal = supervisor.start()
ready = fact(terminal, 20).line.decode()
# The test sends Ctrl-C as soon as it reads this, so it can come before `say` returns.
try:
    say("reader", ready)
    say("typed", typed())
    say("reader", fact(terminal, 0.2).kind)
    rest(60)
except KeyboardInterrupt:
    echo.send(b"still here\n", asks=True)
    say("echo", fact(echo, 20).line.decode())
if "stop" in sys.argv:
    supervisor.stop(0)
    say("stopped")
else:
    echo.pause()
    # Both must really stand still. The other one does since it asked for the terminal.
    until = time.monotonic() + SOON_NS / 10**9
    while set(children().values()) != {"T"}:
        if time.monotonic() > until:
            sys.exit("a bot goes on although it is paused")
        time.sleep(0.01)
    say("paused", *children())
    time.sleep(60)
