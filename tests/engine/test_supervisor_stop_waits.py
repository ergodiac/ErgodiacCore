"""The Python supervisor's process and pipe shutdown waits."""

import os
import sys
import threading
from types import SimpleNamespace
from typing import cast

import pytest
from test_supervisor import HERE, SOON, fact

from ergodiac.engine.supervisor import BotProgram, PlainLauncher, process
from ergodiac.engine.supervisor.launch import Launched, _Plain
from ergodiac.engine.supervisor.process import ProcessSupervisor, _Changes, _ProcessBot


class Clock:
    def __init__(self):
        self.nanoseconds = 0

    def perf_counter_ns(self):
        return self.nanoseconds

    def spend(self, seconds):
        self.nanoseconds += round(seconds * 1_000_000_000)


def test_stop_shares_one_join_wait_between_bots(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(process, "time", clock)
    supervisor = ProcessSupervisor([], PlainLauncher())
    for _ in range(3):
        bot = _ProcessBot(supervisor._changes, None)
        bot._gone.set()
        monkeypatch.setattr(bot, "_threads", [SimpleNamespace(join=clock.spend) for _ in range(2)])
        supervisor._bots.append(bot)
    supervisor.stop(0)
    assert clock.perf_counter_ns() == round(process._PATIENCE * 1_000_000_000)


def test_output_and_log_share_one_drain_wait(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(process, "time", clock)
    bot = _ProcessBot(_Changes(), None)
    monkeypatch.setattr(bot._drained, "wait", clock.spend)
    monkeypatch.setattr(bot._log_ended, "wait", clock.spend)
    bot._await_end(finished_launch())
    assert clock.perf_counter_ns() == round(process._PATIENCE * 1_000_000_000)
    exited = bot.poll(0)
    assert exited is not None
    assert exited.kind == "exited"
    assert exited.at == 0


def finished_launch() -> Launched:
    return cast(
        "Launched",
        SimpleNamespace(
            process=SimpleNamespace(wait=lambda *args: 0, poll=lambda: 0),
            end=lambda: None,
            close=lambda: None,
            resume=lambda: None,
            broken_limit=lambda: None,
            not_started=lambda log: None,
        ),
    )


@pytest.mark.skipif(sys.platform == "win32", reason="Windows jobs close the children's pipes")
def test_open_pipes_do_not_make_an_exited_bot_forced():
    supervisor = ProcessSupervisor([], PlainLauncher())
    bot = _ProcessBot(supervisor._changes, None)
    supervisor._bots.append(bot)
    # Keep the write ends ourselves to model a process outside the bot's group.
    output_read, output_write = os.pipe()
    log_read, log_write = os.pipe()
    output, log = os.fdopen(output_read, "rb"), os.fdopen(log_read, "rb")
    launch = finished_launch()
    bot._launched = launch
    try:
        os.write(output_write, b"last reply\n")
        os.write(log_write, b"last log\n")
        for work, args in (
            (bot._read, (output, launch)),
            (bot._keep_log, (log,)),
            (bot._await_end, (launch,)),
        ):
            thread = threading.Thread(target=work, args=args, daemon=True)
            bot._threads.append(thread)
            thread.start()
        assert supervisor.stop(0) == [False]
        assert bot.wait_gone(supervisor.now() + SOON * 1_000_000)
        assert fact(supervisor, bot).line == b"last reply"
        assert fact(supervisor, bot).kind == "exited"
        assert bot.take_log() == b"last log\n"
        assert output.closed
        assert log.closed
    finally:
        os.close(output_write)
        os.close(log_write)
        for thread in bot._threads:
            thread.join(SOON / 1000)


@pytest.mark.skipif(sys.platform == "win32", reason="uses the plain Unix launcher")
def test_stop_waits_for_slow_end_cleanup(monkeypatch):
    cleaned = threading.Event()
    release = threading.Event()

    def find_reason(_):
        assert release.wait(3)

    monkeypatch.setattr(_Plain, "broken_limit", find_reason)
    monkeypatch.setattr(_Plain, "close", lambda _: cleaned.set())
    supervisor = ProcessSupervisor([BotProgram(("python", "-c", ""), HERE)], PlainLauncher())
    supervisor.start()
    timer = threading.Timer(0.8, release.set)
    timer.start()
    try:
        supervisor.stop(1000)
        assert cleaned.is_set()
    finally:
        release.set()
        timer.join()
        assert cleaned.wait(3)
