"""Promises of the Python supervisor that nobody can see from outside.

What every version must do is in `test_supervisor.py` and `test_fence.py`. The tests here look into
the Python version, and say nothing about another one.
"""

import os
import sys
import threading
from pathlib import Path

import pytest
from scripted import MS
from test_fence import Running, fence, fenced
from test_supervisor import SOON, fact, odd, running

from ergodiac.engine.supervisor.process import _ProcessBot

__all__ = ["fence"]


@pytest.fixture(autouse=True)
def python_version(monkeypatch):
    monkeypatch.setenv("ERGODIAC_SUPERVISOR", "python")


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no process groups")
def test_no_signal_is_sent_to_a_bot_that_has_ended(monkeypatch):
    sent = []
    with running(odd("exit", 0)) as (supervisor, bot):
        assert isinstance(bot, _ProcessBot)
        assert fact(supervisor, bot).line == b"bye"
        assert fact(supervisor, bot).kind == "exited"
        assert bot.wait_gone(supervisor.now() + SOON * MS)
        # From here on, its number may belong to a program that is not a bot.
        monkeypatch.setattr(os, "killpg", lambda *signal: sent.append(signal))
        bot.pause()
        bot.resume()
        bot.end()
        supervisor.stop(0)
    assert sent == []


@fenced
def test_the_switch_that_pauses_a_bot_stays_open(fence):
    def switches():
        links = [file.readlink() for file in Path("/proc/self/fd").iterdir() if file.is_symlink()]
        return [link for link in links if link.name == "cgroup.freeze"]

    with Running(fence, odd("echo")) as (supervisor, bot):
        assert isinstance(bot, _ProcessBot)
        for number in range(20):
            line = b"%d" % number
            bot.pause()
            bot.send(line + b"\n", asks=True)
            bot.resume()
            assert fact(supervisor, bot).line == line
        assert len(switches()) == 1
        bot.end()
        assert fact(supervisor, bot).kind == "exited"
        launched = bot._launched
        assert launched is not None
        launched.pause()  # The group is gone, and this does nothing.
        launched.resume()
    launched.pause()
    assert switches() == []


@fenced
def test_a_bot_can_be_ended_from_inside_a_pause(fence, monkeypatch):
    """A signal handler does this, because it runs in the middle of what the main thread does."""
    write = os.pwrite

    def interrupted(*arguments):
        monkeypatch.setattr(os, "pwrite", write)
        written = write(*arguments)
        bot.end()
        return written

    with Running(fence, odd("echo")) as (supervisor, bot):
        assert isinstance(bot, _ProcessBot)
        bot.send(b"x\n", asks=True)
        assert fact(supervisor, bot).line == b"x"
        launched = bot._launched
        assert launched is not None
        monkeypatch.setattr(os, "pwrite", interrupted)
        pausing = threading.Thread(target=launched.pause, daemon=True)
        pausing.start()
        pausing.join(SOON / 1000)
        if pausing.is_alive():
            # Otherwise the test could not even stop the bot.
            monkeypatch.setattr(launched, "_lock", threading.RLock())
            pytest.fail("the pause and the end wait for each other")
        assert fact(supervisor, bot).kind == "exited"


def test_only_the_group_of_a_bot_is_ever_written_to():
    from ergodiac.engine.supervisor.fence import _Fenced  # noqa: PLC0415  # reason: not on Windows

    for name in ("app.slice", "t3.scope", "ergodiac-1.service", ""):
        with pytest.raises(ValueError, match="not the group of a bot"):
            _Fenced(None, Path("/sys/fs/cgroup") / name, -1)  # pyright: ignore[reportArgumentType]  # reason: never used
