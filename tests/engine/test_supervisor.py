"""The rules of `specs/supervisor/README.md`, with real programs."""

import ctypes
import errno
import io
import json
import os
import signal
import subprocess
import sys
import threading
import time
from contextlib import contextmanager, suppress
from pathlib import Path

import pytest
from kuhn_poker import KuhnPoker
from outside import all_gone, check_nothing_left, children, traces
from scripted import MS

from ergodiac.core.clock import Clock
from ergodiac.core.local import connect
from ergodiac.core.replay_file import read_replay
from ergodiac.engine.match import BotVersion, MatchSettings, play_again, play_match
from ergodiac.engine.supervisor import (
    BotProgram,
    JobLauncher,
    Limits,
    PlainLauncher,
    make_supervisor,
)
from ergodiac.engine.supervisor.launch import environment

HERE = Path(__file__).parent
SOON = 20_000
"""Milliseconds that are always enough, also on a busy machine."""

LAUNCHER = JobLauncher() if sys.platform == "win32" else PlainLauncher()
limited = pytest.mark.skipif(sys.platform == "darwin", reason="macOS does not limit memory")


def odd(*arguments):
    command = ("python", "odd_bot.py", *map(str, arguments))
    return BotProgram(command=command, folder=HERE)


@contextmanager
def running(*programs, grace_ms=0, **options):
    """Start bots, and check that nothing is left of them."""
    before = traces()
    supervisor = make_supervisor(programs, LAUNCHER, **options)
    bots = supervisor.start()
    try:
        yield (supervisor, *bots)
    finally:
        supervisor.stop(grace_ms)
        check_nothing_left(supervisor, before)


def fact(supervisor, bot, ms=SOON):
    """Wait for the next fact, up to a deadline from now."""
    deadline = supervisor.now() + ms * MS
    while True:
        seen = supervisor.changes()
        if (found := bot.poll(deadline)) is not None:
            return found
        supervisor.wait(seen, max(deadline, supervisor.now() + 5 * MS))


def is_running(pid):
    if sys.platform == "win32":  # Here `os.kill` with 0 would send Ctrl+C.
        command = ["tasklist", "/FI", f"PID eq {pid}", "/NH"]
        return (
            str(pid) in subprocess.run(command, capture_output=True, check=True, text=True).stdout
        )
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    if sys.platform != "linux":
        return True
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0]
    except (FileNotFoundError, ProcessLookupError):  # It went in the meantime.
        return False
    return state != "Z"


def soon(condition):
    until = time.monotonic() + SOON / 1000
    while not (holds := condition()) and time.monotonic() < until:
        time.sleep(0.01)
    return holds


def ends(pid):
    return soon(lambda: not is_running(pid))


# Lines and times.


def test_lines_go_there_and_back():
    with running(odd("echo")) as (supervisor, bot):
        before = supervisor.now()
        bot.send(b"one\ntwo\n", asks=True)
        first, second = fact(supervisor, bot), fact(supervisor, bot)
        assert [(f.kind, f.line) for f in (first, second)] == [("reply", b"one"), ("reply", b"two")]
        assert before < first.at <= second.at <= supervisor.now()
        assert bot.started < before


def test_a_bot_that_says_nothing_times_out_and_goes_on():
    with running(odd("echo")) as (supervisor, bot):
        deadline = supervisor.now() + 50 * MS
        found = fact(supervisor, bot, 50)
        assert (found.kind, found.at >= deadline) == ("timeout", True)
        assert supervisor.now() >= found.at
        bot.send(b"x\n", asks=True)
        assert fact(supervisor, bot).line == b"x"


def test_a_late_line_is_a_fact_for_the_next_deadline():
    with running(odd("delay", 0.3)) as (supervisor, bot):
        fact(supervisor, bot, 1)
        bot.send(b"x\n", asks=True)
        assert fact(supervisor, bot, 20).kind == "timeout"
        assert fact(supervisor, bot).line == b"x"


def test_a_line_that_came_in_time_counts_when_the_loop_is_slow():
    with running(odd("echo")) as (supervisor, bot):
        bot.send(b"x\n", asks=True)
        seen, until = supervisor.changes(), supervisor.now() + SOON * MS
        supervisor.wait(seen, until)
        deadline = supervisor.now()
        time.sleep(0.05)
        found = bot.poll(deadline)
        assert found is not None
        assert (found.kind, found.at <= deadline) == ("reply", True)


def lateness(work):
    """Say how much later than the bot itself the supervisor noted an answer, during some work."""
    with running(odd("clock", 0.2)) as (supervisor, bot):
        bot.send(b"warm\n", asks=True)
        assert fact(supervisor, bot).kind == "reply"
        bot.send(b"x\n", asks=True)
        time.sleep(0.05)  # The line is on its way before the work starts.
        work(supervisor)
        found = fact(supervisor, bot)
        late = found.at - int(found.line)  # Both use the clock of the system.
        assert late >= 0
        return late / MS


def test_python_code_that_is_busy_does_not_hold_up_the_time():
    def calculate(supervisor):
        until = supervisor.now() + 1000 * MS
        while supervisor.now() < until:
            pass

    # The Python version is up to about 10 ms late here. The rest is for a busy machine.
    assert lateness(calculate) < 500


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no `usleep`")
@pytest.mark.xfail(
    make_supervisor([], LAUNCHER).report["implementation"] == "python",
    strict=False,  # On a busy machine, the bot may answer before or after the call.
    reason="the Python version can note no time during a call that keeps Python's lock",
)
def test_a_long_call_into_c_does_not_hold_up_the_time():
    # `PyDLL` keeps the lock during the call, as reading a large JSON text does.
    assert lateness(lambda _: ctypes.PyDLL(None).usleep(1_000_000)) < 500


def test_bots_do_not_wait_for_each_other():
    with running(odd("delay", 0.6), odd("echo"), odd("deaf")) as (supervisor, slow, quick, deaf):
        for bot in (slow, quick):
            bot.send(b"warm\n", asks=True)
            assert fact(supervisor, bot).kind == "reply"
        assert fact(supervisor, deaf).line == b"ready"
        start = supervisor.now()
        for bot in (deaf, slow, quick):
            bot.send(b"x" * 60_000 + b"\n", asks=True)
        took = [(fact(supervisor, bot).at - start) / MS for bot in (slow, quick)]
        assert took[0] >= 580  # Windows may wake a program up to 16 ms early.
        assert took[1] < took[0]


@pytest.mark.parametrize(("mode", "line"), [("bytes", b"\xff\x00")])
def test_the_supervisor_does_not_judge_a_line(mode, line):
    with running(odd(mode)) as (supervisor, bot):
        assert fact(supervisor, bot).line == line


def test_half_a_line_is_no_line():
    with running(odd("half")) as (supervisor, bot):
        assert fact(supervisor, bot, 500).kind == "timeout"


def test_the_longest_line():
    with running(odd("lines", 65_535, 65_536, 200_000, 3)) as (supervisor, bot):
        found = [fact(supervisor, bot) for _ in range(4)]
        assert [f.kind for f in found] == ["reply", "too_long", "too_long", "reply"]
        assert (len(found[0].line), len(found[3].line)) == (65_535, 3)


# The end of a bot.


@pytest.mark.parametrize("code", [0, 3])
def test_the_last_lines_come_before_the_end(code):
    with running(odd("exit", code)) as (supervisor, bot):
        assert fact(supervisor, bot).line == b"bye"
        final = fact(supervisor, bot)
        assert (final.kind, final.detail) == ("exited", f"it ended with code {code}")
        bot.send(b"too late\n")
        assert fact(supervisor, bot) is final


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no signals")
@pytest.mark.parametrize("number", [9, 15])
def test_a_signal_can_end_a_bot(number):
    with running(odd("signal", number)) as (supervisor, bot):
        assert fact(supervisor, bot).line == b"bye"
        final = fact(supervisor, bot)
        assert (final.kind, final.detail) == ("exited", f"it ended with code -{number}")


def test_a_bot_that_closes_its_output_has_ended():
    with running(odd("closes")) as (supervisor, bot):
        assert fact(supervisor, bot).kind == "exited"


@pytest.mark.parametrize(
    "command", [("no-such-program",), ("./missing",), ("./odd_bot.txt",), (str(HERE),)]
)
def test_a_command_that_cannot_run_is_the_bots_fault(command, tmp_path):
    (tmp_path / "odd_bot.txt").write_text("not a program")
    program = BotProgram(command=command, folder=tmp_path)
    with running(program, odd("echo")) as (supervisor, bot, other):
        found = fact(supervisor, bot)
        assert found.kind == "not_started"
        assert found.by_bot
        assert "odd_bot" not in found.detail
        if sys.platform != "win32":
            # The text can reach the replay, so it is the same in every version.
            assert found.detail in {os.strerror(errno.ENOENT), os.strerror(errno.EACCES)}
        bot.send(b"x\n")
        other.send(b"x\n")
        assert fact(supervisor, other).kind == "reply"


# Limits.


@pytest.mark.parametrize("mode", ["flood", "flood_long"])
def test_a_bot_cannot_write_without_end(mode):
    known = children()
    with running(odd(mode)) as (supervisor, bot):
        kinds = []
        while (found := fact(supervisor, bot)).kind in {"reply", "too_long"}:
            kinds.append(found.kind)
        assert (found.kind, found.detail) == ("limit_exceeded", "it wrote too much")
        assert kinds == (["reply"] * 101 if mode == "flood" else ["too_long"])
        assert all_gone(supervisor, known, SOON / 1000)


def test_a_bot_that_does_not_read_holds_nobody_up():
    with running(odd("deaf")) as (supervisor, bot):
        assert fact(supervisor, bot).line == b"ready"
        before = supervisor.now()
        for _ in range(9):
            bot.send(b"x" * (1 << 20))
        assert supervisor.now() - before < 1000 * MS
        assert bot.poll(supervisor.now() + 1000 * MS) is None  # It still has time to read.
        found = fact(supervisor, bot, 50)
        assert (found.kind, found.detail) == ("limit_exceeded", "it did not read what it was sent")


def test_a_bot_that_answers_without_reading_is_stopped():
    known = children()
    with running(odd("deaf")) as (supervisor, bot):
        assert fact(supervisor, bot).line == b"ready"
        assert bot.judge_unread(supervisor.now()) is None
        for _ in range(9):
            bot.send(b"x" * (1 << 20))
        found = bot.judge_unread(supervisor.now())
        assert found is not None
        assert (found.kind, found.detail) == ("limit_exceeded", "it did not read what it was sent")
        assert all_gone(supervisor, known, SOON / 1000)


def test_a_long_log_is_cut():
    with running(odd("noise")) as (supervisor, bot):
        assert fact(supervisor, bot).line == b"done"
        supervisor.stop(SOON)
        assert bot.take_log() == b"z" * (1 << 20)


@limited
def test_memory_is_limited():
    limits = Limits(memory_bytes=500 << 20)
    with running(odd("hungry"), limits=limits) as (supervisor, bot):
        assert fact(supervisor, bot).line == b"ready"
        bot.send(b"eat\n", asks=True)
        assert fact(supervisor, bot).kind == "exited"
        assert b"MemoryError" in bot.take_log()


@pytest.mark.skipif(sys.platform != "win32", reason="job objects need Windows")
def test_what_holds_on_windows():
    assert LAUNCHER.protections.missing() == [
        *("runner_hidden", "files_hidden", "no_network", "own_core")
    ]


@pytest.mark.skipif(sys.platform != "win32", reason="job objects need Windows")
def test_processes_are_limited_on_windows():
    with running(odd("children"), limits=Limits(processes=1)) as (supervisor, bot):
        assert fact(supervisor, bot).kind == "exited"
    with running(odd("children"), limits=Limits(processes=4)) as (supervisor, bot):
        assert fact(supervisor, bot).kind == "reply"


# Pausing and stopping.


def test_a_paused_bot_does_nothing_until_it_goes_on():
    with running(odd("echo")) as (supervisor, bot):
        bot.send(b"one\n", asks=True)
        assert fact(supervisor, bot).line == b"one"
        bot.pause()
        bot.send(b"two\n", asks=True)
        assert fact(supervisor, bot, 200).kind == "timeout"
        bot.resume()
        assert fact(supervisor, bot).line == b"two"


def test_a_pause_right_after_the_start_holds():
    with running(odd("echo")) as (supervisor, bot):
        bot.pause()
        bot.send(b"x\n", asks=True)
        assert fact(supervisor, bot, 1000).kind == "timeout"
        bot.resume()
        assert fact(supervisor, bot).line == b"x"


def test_a_paused_bot_can_be_ended():
    with running(odd("echo")) as (supervisor, bot):
        bot.pause()
        bot.end()
        assert fact(supervisor, bot).kind == "exited"


def test_a_paused_bot_can_finish_when_the_match_ends():
    with running(odd("echo")) as (supervisor, bot):
        bot.send(b"x\n", asks=True)
        assert fact(supervisor, bot).kind == "reply"
        bot.pause()
        assert supervisor.stop(SOON) == [False]


def test_a_bot_that_stays_is_ended():
    with running(odd("deaf"), odd("silent")) as (supervisor, stays, goes):
        assert fact(supervisor, stays).line == b"ready"
        goes.send(b"x\n")
        before = supervisor.now()
        assert supervisor.stop(1500) == [True, False]
        assert supervisor.now() - before >= 1500 * MS


@pytest.mark.parametrize("mode", ["children", "orphan"])
def test_children_end_with_the_bot(mode):
    with running(odd(mode)) as (supervisor, bot):
        pid = json.loads(fact(supervisor, bot).line)["pid"]
        if mode == "orphan":
            assert fact(supervisor, bot).kind == "exited"
        else:
            assert is_running(pid)
            supervisor.stop(0)
        assert ends(pid)


@pytest.mark.skipif(sys.platform != "linux", reason="only tried on Linux")
def test_a_program_that_gets_the_number_of_a_bot_is_left_alone():
    sleep = [sys.executable, "-c", "import time; time.sleep(60)"]
    strangers = []
    known = children()
    with running(odd("proper")) as (supervisor, bot):
        [number] = children(known)
        try:
            # A program that has ended belongs to its group until somebody waits for it. So this one
            # keeps the group, and another can still join it after the end of the bot.
            strangers.append(subprocess.Popen(sleep, process_group=number))
            bot.send(b'{"type": "end"}\n')
            assert fact(supervisor, bot).kind == "exited"
            assert soon(lambda: set(children(known).values()) == {"Z"})
            strangers.append(subprocess.Popen(sleep, process_group=number))
            stranger = strangers[1].pid
            bot.pause()
            assert children()[stranger] not in {"T", "Z"}
            os.kill(stranger, signal.SIGSTOP)
            assert soon(lambda: children()[stranger] == "T")
            bot.resume()
            bot.end()
            supervisor.stop(0)
            assert children()[stranger] == "T"
        finally:
            for program in strangers:
                program.kill()
                program.wait()


# What a bot can see.


def read_all(file):
    """Read what a terminal shows, until no program uses it."""
    with suppress(OSError):  # How Linux says that this is the end.
        while os.read(file, 1024):
            pass
    os.close(file)


@contextmanager
def in_terminal(*arguments):
    """Start a runner with a terminal of its own. Give it, its keyboard, and what it says."""
    keyboard, screen = os.openpty()
    # As a terminal window does. On macOS, a program cannot end before all that its terminal shows
    # has been read, not even if it is killed.
    threading.Thread(target=read_all, args=(os.dup(keyboard),), daemon=True).start()
    command = [sys.executable, "runner_in_terminal.py", *arguments]
    with (
        os.fdopen(keyboard, "wb", buffering=0) as keys,
        subprocess.Popen(
            command, cwd=HERE, stdin=screen, stdout=subprocess.PIPE, start_new_session=True
        ) as runner,
    ):
        os.close(screen)
        try:
            yield runner, keys, iter(runner.stdout or [])
        finally:
            runner.kill()


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no such terminals")
def test_the_terminal_belongs_to_the_runner():
    with in_terminal("stop") as (runner, keys, said):
        assert next(said) == b"reader ready\n"
        # A bot that reads the terminal takes nothing from the runner. It only stands still.
        keys.write(b"hello\n")
        assert next(said) == b"typed hello\n"
        assert next(said) == b"reader timeout\n"
        keys.write(b"\x03")  # Ctrl+C reaches the runner, and no bot.
        assert next(said) == b"echo still here\n"
        assert next(said) == b"stopped\n"
        assert runner.wait() == 0


@pytest.mark.skipif(sys.platform == "win32", reason="Windows ends them with the job")
def test_paused_bots_end_if_the_runner_is_killed():
    with in_terminal() as (runner, keys, said):
        assert next(said) == b"reader ready\n"
        keys.write(b"\x03")
        assert next(said) == b"echo still here\n"
        word, *pids = next(said).split()
        assert word == b"paused"
        runner.kill()
        runner.wait()
        assert all(ends(int(pid)) for pid in pids)


def test_a_bot_gets_nothing_of_the_runner(monkeypatch, tmp_path):
    monkeypatch.setenv("SECRET_TOKEN", "private")
    with (tmp_path / "open").open("w") as file:
        os.set_inheritable(file.fileno(), True)  # noqa: FBT003  # reason: it takes no name
        with running(odd("echo"), odd("looks")) as (supervisor, _, bot):
            seen = json.loads(fact(supervisor, bot).line)
    assert "SECRET_TOKEN" not in seen["environment"]
    assert seen["environment"]["OMP_NUM_THREADS"] == "1"
    assert Path(seen["folder"]).samefile(HERE)
    # The three pipes, the bot's own copy of its output, and the folder that it lists.
    assert len(seen["files"]) == (5 if sys.platform == "linux" else 0)


def test_the_environment_is_short():
    runner = {"PATH": "/bin", "HOME": "/home/somebody", "PYTHONPATH": "x", "SystemRoot": "C:"}
    names = set(environment(runner))
    assert names >= {"PATH", "SystemRoot"}
    assert not names & {"HOME", "PYTHONPATH"}


def test_the_lines_to_each_bot_can_be_kept(tmp_path):
    with running(odd("echo"), odd("exit", 0), copies=tmp_path) as (supervisor, bot, _):
        bot.send(b"one\n", asks=True)
        bot.send(b"two\n", asks=True)
        fact(supervisor, bot)
        fact(supervisor, bot)
        supervisor.stop(SOON)
    assert (tmp_path / "bot0.jsonl").read_bytes() == b"one\ntwo\n"


def test_a_copy_that_cannot_be_written_blames_nobody(tmp_path):
    (tmp_path / "bot0.jsonl").write_text("old")
    with running(odd("echo"), copies=tmp_path) as (supervisor, bot):
        bot.send(b"one\n", asks=True)
        found = fact(supervisor, bot)
        assert (found.kind, "bot0.jsonl" in found.detail) == ("supervisor_failed", True)
    assert (tmp_path / "bot0.jsonl").read_text() == "old"


# Whole matches with real programs.


def match(*modes, per_move_ms=SOON):
    before = traces()
    supervisor = make_supervisor([odd(mode) for mode in modes], LAUNCHER)
    settings = MatchSettings(
        match_id="m",
        game_version="1",
        bots=tuple(BotVersion(name=mode, version_hash="0" * 64) for mode in modes),
        clock=Clock(handshake_ms=SOON, per_move_ms=per_move_ms, bank_ms=0),
    )
    file = io.BytesIO()
    kept = []
    file.close = lambda: kept.append(file.getvalue())
    report = play_match(settings, connect(KuhnPoker, {"hands": 3}), supervisor, file)
    replay = read_replay(io.BytesIO(kept[0]))
    if replay.steps:
        assert play_again(replay, connect(KuhnPoker, {"hands": 3})) is None
    check_nothing_left(supervisor, before)
    return report, replay


def test_a_match_between_programs():
    report, replay = match("proper", "proper")
    assert (report.result.status, report.result.faults) == ("completed", ())
    assert report.names == ("proper", "proper")
    header = replay.header
    assert header is not None
    assert header.supervisor is not None
    assert (header.supervisor["launcher"], header.pinned) == (LAUNCHER.name, False)


def test_a_program_that_crashes_forfeits():
    report, _ = match("proper", "crash")
    [fault] = report.result.faults
    assert (fault.seat, fault.code) == (1, "crash")
    assert report.result.outcome is not None
    assert report.result.outcome.forfeits == (1,)
    assert b"lost my way" in report.logs[1]


def test_a_program_that_does_not_start_calls_the_match_off():
    report, _ = match("proper", "closes")
    assert [(fault.seat, fault.code) for fault in report.result.faults] == [(1, "crash")]
    assert report.result.status == "void"


def test_a_slow_program_loses_only_its_moves():
    report, replay = match("slow", "proper", per_move_ms=400)
    assert report.result.status == "completed"
    records = [a for step in replay.steps for a in step.actions if a.seat == 0]
    assert records[1].status == "timeout"
    assert records[1].wall_ns == 400 * MS
    assert report.result.outcome is not None
    assert report.result.outcome.forfeits == ()
