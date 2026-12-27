"""Runs two bots from a terminal, for `test_supervisor.py`. One of them reads that terminal."""

import fcntl
import os
import signal
import sys
import termios
import time
from pathlib import Path

from ergodiac.engine.supervisor import BotProgram, PlainLauncher, ProcessSupervisor

SOON_NS = 20 * 10**9


def say(*words):
    os.write(1, " ".join(map(str, words)).encode() + b"\n")


def fact(bot, seconds):
    deadline = supervisor.now() + int(seconds * 10**9)
    while (found := bot.poll(deadline)) is None:
        supervisor.wait(supervisor.changes(), deadline)
    return found


# Tests that run in the background, or with nohup, pass on that these are ignored.
signal.signal(signal.SIGINT, signal.default_int_handler)
signal.signal(signal.SIGHUP, signal.SIG_DFL)

# The standard input becomes the terminal of this session, as in a terminal window.
fcntl.ioctl(0, termios.TIOCSCTTY, 0)
programs = [
    BotProgram(("python", "odd_bot.py", mode), Path(__file__).parent)
    for mode in ("echo", "terminal")
]
supervisor = ProcessSupervisor(programs, PlainLauncher())
echo, terminal = supervisor.start()
ready = fact(terminal, 20).line.decode()
# The test sends Ctrl-C as soon as it reads this, so it can come before `say` returns.
try:
    say("reader", ready)
    say("typed", input())
    say("reader", fact(terminal, 0.2).kind)
    time.sleep(60)
except KeyboardInterrupt:
    echo.send(b"still here\n", asks=True)
    say("echo", fact(echo, 20).line.decode())
if "stop" in sys.argv:
    supervisor.stop(0)
    say("stopped")
else:
    echo.pause()
    pids = [bot._launched.process.pid for bot in (echo, terminal) if bot._launched is not None]
    os.waitpid(pids[0], os.WUNTRACED)  # Until it is really stopped.
    say("paused", *pids)
    time.sleep(60)
