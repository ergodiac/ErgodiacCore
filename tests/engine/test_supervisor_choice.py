"""Choose a supervisor, and run real programs through the Rust bindings."""

import errno
import json
import os
import signal
import sys
import time
from functools import partial
from importlib.util import find_spec
from threading import Event, Thread
from types import SimpleNamespace

import pytest
from kuhn_poker import KuhnPoker
from test_supervisor import fact, odd

from ergodiac.core.clock import Clock
from ergodiac.core.local import connect
from ergodiac.core.replay_file import read_replay
from ergodiac.engine import BotEntry, MatchRequest, __version__, run_match
from ergodiac.engine.supervisor import (
    BotProgram,
    Endable,
    Fence,
    PlainLauncher,
    ProcessSupervisor,
    make_supervisor,
)
from ergodiac.engine.supervisor import choice as selection


@pytest.mark.parametrize(
    ("platform", "setting", "version", "expected"),
    [
        ("linux", None, None, "python"),
        ("linux", None, __version__, "rust"),
        ("linux", "rust", __version__, "rust"),
        ("linux", "rust", None, "Install ergodiac-native"),
        ("linux", None, "0.invalid", "to match the engine"),
        ("linux", "rust", "0.invalid", "to match the engine"),
        ("linux", "python", "0.invalid", "python"),
        ("linux", "", __version__, "to rust or python"),
        ("linux", "other", __version__, "to rust or python"),
        ("darwin", None, __version__, "python"),
        ("win32", "rust", None, "needs Linux"),
    ],
)
def test_selection(monkeypatch, platform, setting, version, expected):
    def load(name):
        assert name == "ergodiac.native"
        assert platform == "linux"
        assert setting != "python"
        if version is None:
            raise ModuleNotFoundError(name=name)
        return SimpleNamespace(__version__=version, Match=object)

    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(selection, "import_module", load)
    if setting is None:
        monkeypatch.delenv("ERGODIAC_SUPERVISOR", raising=False)
    else:
        monkeypatch.setenv("ERGODIAC_SUPERVISOR", setting)
    if expected in ("rust", "python"):
        supervisor = make_supervisor([], PlainLauncher())
        assert supervisor.report["implementation"] == expected
        assert isinstance(supervisor, ProcessSupervisor) == (expected == "python")
    else:
        with pytest.raises(ValueError, match=expected):
            make_supervisor([], PlainLauncher())


@pytest.fixture
def rust(monkeypatch):
    if sys.platform != "linux" or find_spec("ergodiac.native") is None:
        pytest.skip("the Linux wheel for ergodiac-native is needed")
    monkeypatch.setenv("ERGODIAC_SUPERVISOR", "rust")


@pytest.mark.usefixtures("rust")
def test_lines_pause_and_resume():
    supervisor = make_supervisor([odd("echo")], PlainLauncher())
    try:
        [bot] = supervisor.start()
        before = time.perf_counter_ns()
        bot.send(b"one\n", asks=True)
        first = fact(supervisor, bot)
        assert (first.kind, first.line) == ("reply", b"one")
        assert bot.started <= before <= first.at <= time.perf_counter_ns()
        bot.pause()
        bot.send(b"two\n", asks=True)
        assert fact(supervisor, bot, 150).kind == "timeout"
        bot.resume()
        assert fact(supervisor, bot).line == b"two"
    finally:
        supervisor.stop(0)


@pytest.mark.usefixtures("rust")
def test_deaf_and_flooding_bots():
    supervisor = make_supervisor([odd("deaf"), odd("flood")], PlainLauncher())
    try:
        deaf, flood = supervisor.start()
        assert fact(supervisor, deaf).line == b"ready"
        deaf.send(b"x" * (9 << 20) + b"\n", asks=True)
        assert fact(supervisor, deaf, 100).kind == "limit_exceeded"
        assert all(fact(supervisor, flood).kind == "reply" for _ in range(101))
        assert fact(supervisor, flood).kind == "limit_exceeded"
    finally:
        supervisor.stop(0)


@pytest.mark.usefixtures("rust")
def test_kuhn_poker_and_the_authors_copy(tmp_path):
    folder = tmp_path / "bot"
    folder.mkdir()
    (folder / "bot.py").write_bytes((odd("proper").folder / "odd_bot.py").read_bytes())
    copies = tmp_path / "copies"
    copies.mkdir()
    replay = tmp_path / "match.jsonl"
    entry = BotEntry(name="first", folder=folder, command=("python", "bot.py", "proper"))
    clock = Clock(handshake_ms=20_000, per_move_ms=20_000, bank_ms=0)
    report = run_match(
        MatchRequest(bots=(entry, entry), clock=clock),
        connect(KuhnPoker),
        replay,
        launcher=PlainLauncher(),
        author_files=copies,
    )
    assert (report.result.status, report.result.notes) == ("completed", ())
    with replay.open("rb") as file:
        header = read_replay(file).header
    assert header is not None
    assert header.supervisor is not None
    assert header.supervisor["implementation"] == "rust"
    lines = [json.loads(line) for line in (copies / "bot0.jsonl").read_bytes().splitlines()]
    assert (lines[0]["type"], lines[-1]["type"]) == ("hello", "end")
    assert (copies / "bot0.log").read_bytes() == b""


@pytest.mark.usefixtures("rust")
def test_a_failed_plan_is_reported_and_the_launcher_is_told():
    plain = PlainLauncher()

    class Launcher:
        name = plain.name
        cores = plain.cores
        protections = plain.protections

        def plan(self, program, limits, seat):
            if seat == 0:
                raise FileNotFoundError(errno.ENOENT, "missing command")
            return plain.plan(program, limits, seat)

        def started(self, bot):
            called.append(bot)

    called: list[Endable | None] = []
    supervisor = make_supervisor([odd("echo"), odd("echo"), odd("echo")], Launcher())
    try:
        missing, bot, last = supervisor.start()
        assert called == [None, bot, last]
        found = fact(supervisor, missing)
        assert (found.kind, found.detail, found.by_bot) == ("not_started", "missing command", True)
    finally:
        assert supervisor.stop(1_000) == [False, False, False]


@pytest.mark.usefixtures("rust")
@pytest.mark.parametrize("stopping", [False, True])
def test_a_signal_can_end_a_bot_during_wait_or_stop(stopping):
    class SignalError(Exception):
        pass

    supervisor = make_supervisor([odd("deaf")], PlainLauncher())
    [bot] = supervisor.start()
    assert fact(supervisor, bot).line == b"ready"

    def interrupt(_number, _frame):
        bot.end()
        raise SignalError

    previous = signal.signal(signal.SIGALRM, interrupt)
    try:
        call = (
            partial(supervisor.stop, 5_000)
            if stopping
            else partial(supervisor.wait, supervisor.changes(), supervisor.now() + 5_000_000_000)
        )
        before = time.monotonic()
        signal.setitimer(signal.ITIMER_REAL, 0.1)
        with pytest.raises(SignalError):
            call()
        assert time.monotonic() - before < 2
        assert fact(supervisor, bot).kind == "exited"
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
        supervisor.stop(0)


@pytest.mark.usefixtures("rust")
def test_the_fence_holds():
    assert Fence().problems == {}


@pytest.mark.usefixtures("rust")
@pytest.mark.parametrize("stopping", [False, True])
def test_signals_are_handled_in_the_order_they_were_sent(stopping):
    supervisor = make_supervisor([odd("deaf")], PlainLauncher())
    [bot] = supervisor.start()
    assert fact(supervisor, bot).line == b"ready"
    numbers = (signal.SIGTERM, signal.SIGINT)
    received = []

    def receive(number, _frame):
        received.append(number)
        if len(received) == len(numbers):
            bot.end()

    def send():
        time.sleep(0.115)
        os.kill(os.getpid(), numbers[0])
        time.sleep(0.02)
        os.kill(os.getpid(), numbers[1])

    previous = {number: signal.signal(number, receive) for number in numbers}
    sender = Thread(target=send)
    sender.start()
    try:
        if stopping:
            supervisor.stop(2_000)
        else:
            supervisor.wait(supervisor.changes(), supervisor.now() + 2_000_000_000)
        assert received == list(numbers)
    finally:
        sender.join()
        for number, handler in previous.items():
            signal.signal(number, handler)
        supervisor.stop(0)


@pytest.mark.usefixtures("rust")
@pytest.mark.parametrize("method", ["now", "changes"])
def test_the_clock_and_changes_do_not_wait_for_another_thread(method):
    supervisor = make_supervisor([], PlainLauncher())
    entered = Event()
    finished = Event()
    seen = supervisor.changes()

    def wait():
        until = supervisor.now() + 1_500_000_000
        entered.set()
        supervisor.wait(seen, until)
        finished.set()

    thread = Thread(target=wait)
    thread.start()
    try:
        assert entered.wait(5)
        time.sleep(0.1)
        before = time.monotonic()
        if method == "now":
            supervisor.now()
        else:
            supervisor.changes()
        assert time.monotonic() - before < 0.5
        assert not finished.is_set()
    finally:
        thread.join()
        supervisor.stop(0)


@pytest.mark.usefixtures("rust")
def test_a_bot_starts_without_the_runners_inheritable_file(tmp_path):
    path = tmp_path / "runner-file"
    code = """
import os, sys
print(any(os.path.realpath("/proc/self/fd/" + fd) == sys.argv[1]
          for fd in os.listdir("/proc/self/fd")))
"""
    program = BotProgram(("python", "-c", code, str(path.resolve())), tmp_path)
    supervisor = make_supervisor([program], PlainLauncher())
    with path.open("wb") as file:
        inheritable = True
        os.set_inheritable(file.fileno(), inheritable)
        try:
            [bot] = supervisor.start()
            found = fact(supervisor, bot)
            assert (found.kind, found.line) == ("reply", b"False")
            assert not os.get_inheritable(file.fileno())
        finally:
            supervisor.stop(0)
