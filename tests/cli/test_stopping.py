"""A command that is told to stop leaves no bot behind."""

import os
import signal
import subprocess
import sys
import time
from contextlib import suppress

import pytest

from ergodiac.cli.problem import Stopped
from ergodiac.cli.stopping import bot_launcher
from ergodiac.engine.supervisor import BotProgram, PlainLauncher, ProcessSupervisor

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="Windows ends the bots by itself")

# A bot that says who it is, and then waits.
WAITS = (
    "import os, time",
    "from pathlib import Path",
    "Path(f'../{os.getpid()}.pid').touch()",
    "time.sleep(60)",
)


@pytest.fixture(autouse=True)
def usual_signals():
    """A shell script starts its background jobs with Ctrl+C switched off, perhaps also pytest."""
    before = signal.signal(signal.SIGINT, signal.default_int_handler)
    yield
    signal.signal(signal.SIGINT, before)


def until(found):
    end = time.monotonic() + 20
    while not (result := found()) and time.monotonic() < end:
        time.sleep(0.01)
    return result


def is_gone(pid):
    with suppress(ProcessLookupError):
        os.kill(pid, 0)
        return False
    return True


def start(*before):
    command = [*before, sys.executable, "-m", "ergodiac.cli", "match", "take_stones", "waits"]
    return subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


@pytest.mark.parametrize(
    ("signals", "status"),
    [
        (["SIGINT"], 130),
        (["SIGINT", "SIGINT", "SIGTERM"], 130),
        (["SIGTERM", "SIGINT"], 143),
        (["SIGHUP"], 129),
    ],
)
def test_no_bot_is_left(signals, status, bot, folder):
    bot("waits", *WAITS)
    with start() as command:
        [file] = until(lambda: list(folder.glob("*.pid")))
        for name in signals:
            command.send_signal(getattr(signal, name))
            time.sleep(0.02)
        _, errors = command.communicate(timeout=20)
    assert b"Traceback" not in errors
    # A signal that comes while Python itself is ending gives the status of that signal.
    assert command.returncode in {status, -signal.SIGINT, -signal.SIGTERM}
    assert until(lambda: is_gone(int(file.stem)))


def test_nohup_still_works(bot, folder):
    bot("waits", *WAITS)
    with start("nohup") as command:
        assert until(lambda: list(folder.glob("*.pid")))
        command.send_signal(signal.SIGHUP)
        with pytest.raises(subprocess.TimeoutExpired):
            command.wait(0.3)
        command.send_signal(signal.SIGTERM)
        command.communicate(timeout=20)


def test_a_signal_while_a_bot_starts_waits_for_it(monkeypatch, tmp_path):
    started = []
    plan = PlainLauncher.plan

    def plan_with_signal(self, program, limits, seat):
        os.kill(os.getpid(), signal.SIGINT)
        return plan(self, program, limits, seat)

    def started_with_signal(self, bot):
        os.kill(os.getpid(), signal.SIGINT)
        started.append(bot)

    monkeypatch.setattr(PlainLauncher, "plan", plan_with_signal)
    monkeypatch.setattr(PlainLauncher, "started", started_with_signal)
    program = BotProgram(("python", "-c", "import time; time.sleep(60)"), tmp_path)
    with bot_launcher() as launcher:
        supervisor = ProcessSupervisor([program], launcher)
        try:
            with pytest.raises(Stopped) as stopped:
                supervisor.start()
            assert stopped.value.status == 130
            [bot] = started
            assert bot is not None
            assert supervisor.stop(20_000) == [False]
            found = bot.poll(supervisor.now())
            assert found is not None
            assert (found.kind, found.detail) == ("exited", "it ended with code -9")
        finally:
            supervisor.stop(0)
    assert signal.getsignal(signal.SIGINT) is signal.default_int_handler


def test_a_second_signal_does_not_disturb_the_end():
    finished = []

    def work():
        try:
            os.kill(os.getpid(), signal.SIGTERM)
        finally:
            for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
                os.kill(os.getpid(), number)
            finished.append(True)

    with pytest.raises(Stopped) as stopped, bot_launcher():
        work()
    assert (stopped.value.status, finished) == (143, [True])
