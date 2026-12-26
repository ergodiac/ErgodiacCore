"""One slip costs one move, and the log explains it. Each test starts a real bot program."""

import contextlib
import json
import os
import subprocess
import sys
import threading

import pytest
from take_stones import TakeStones
from talk import CLOCK, END, act, bot, event, hello, talk

from ergodiac.core.clock import Clock
from ergodiac.core.local import connect
from ergodiac.core.replay_file import read_replay
from ergodiac.engine import BotEntry, MatchRequest, run_match
from ergodiac.engine.supervisor import PlainLauncher

TAKE_ONE = """
def act(self, request):
    return {"kind": "take", "count": 1}
"""
# The bytes of a message whose move has the field `x` with an empty text.
AROUND = len(b'{"type":"action","id":1,"action":{"kind":"take","x":""}}\n')
COUNTS = """
def events(self, events):
    for event in events:
        self.taken = getattr(self, "taken", 0) + event["payload"]["count"]
"""


LOST = (
    "The engine did not use a move from your bot in {}, because of invalid:"
    " count is outside 1 to 3."
)


def notice(number, reason="count is outside 1 to 3", applied=None):
    return event(
        "ergodiac.invalid", request_id=number, code="invalid", reason=reason, applied=applied
    )


def test_a_slip_in_a_match_costs_only_that_move(tmp_path):
    slips = (
        COUNTS
        + """
def act(self, request):
    if request.id == 1:
        return {"kind": "take", "count": 9}
    if request.id == 2:
        return {}["stones"]
    return {"kind": "take", "count": 1}
"""
    )
    for name, methods in {"slips": slips, "simple": COUNTS + TAKE_ONE}.items():
        (tmp_path / name).mkdir()
        (tmp_path / name / "bot.py").write_text(bot(methods))
    logs = tmp_path / "logs"
    logs.mkdir()
    report = run_match(
        MatchRequest(
            bots=tuple(BotEntry(name=n, folder=tmp_path / n) for n in ("slips", "simple")),
            clock=CLOCK,
        ),
        connect(TakeStones, {"stones": 13}),
        tmp_path / "match.jsonl",
        launcher=PlainLauncher(),
        author_files=logs,
    )
    assert report.result.outcome is not None
    assert report.result.outcome.forfeits == ()
    with (tmp_path / "match.jsonl").open("rb") as file:
        steps = read_replay(file).steps
    statuses = [record.status for step in steps for record in step.actions if record.seat == 0]
    assert statuses[:3] == ["invalid", "error", "ok"]
    assert set(statuses[2:]) == {"ok"}
    log = (logs / "bot0.log").read_text()
    assert log.count("The engine did not use a move from your bot in step ") == 2
    assert log.count("Your code failed in act() in step ") == 1
    assert "events()" not in log


def test_notices_of_the_engine_go_to_the_log(tmp_path):
    source = bot("def events(self, events): print(*[e['kind'] for e in events])\n" + TAKE_ONE)
    mixed = json.loads(event(count=1))
    mixed["events"] = json.loads(notice(1, applied={"kind": "take"}))["events"] + mixed["events"]
    lines = [act(1), json.dumps(mixed).encode() + b"\n", notice(8), act(2), END]
    done = talk(tmp_path, source, hello(), *lines)
    assert done.log.splitlines() == [
        LOST.format("step 2") + ' {"kind": "take"} was played instead.',
        "taken",
        LOST.format("request 8") + " Nothing was played instead.",
    ]
    assert done.types == ["ready", "action", "action"]


def test_the_next_move_pays_for_the_first_error_in_events(tmp_path):
    source = bot("def events(self, events): raise ValueError(events[0]['kind'])\n" + TAKE_ONE)
    done = talk(tmp_path, source, hello(), event("one"), event("two"), act(1), act(2), END)
    assert done.errors == [(1, "ValueError: one")]
    assert done.types == ["ready", "error", "action"]


@pytest.mark.parametrize(
    ("move", "words"),
    [
        ("'x': [{'$y': 1}]", 'move["x"][0] has the key "$y". Keys that start with $ are reserved'),
        (
            "'x': 'a' * 70_000",
            f"the move is too long: {70_000 + AROUND} bytes, and 65536 are allowed",
        ),
        ("'x': [1] * 10_001", "the move has too many values: 10006, and 10000 are allowed"),
        ("'x': 10**400", 'move["x"] is outside -9007199254740991 to 9007199254740991'),
    ],
)
def test_a_move_that_the_engine_would_not_read_is_explained(tmp_path, move, words):
    source = bot(f"def act(self, request): return {{'kind': 'take', {move}}}")
    done = talk(tmp_path, source, hello(), act(1), END)
    assert done.errors == [(1, words)]
    assert done.log == f"Your code failed in act() in step 2.\n{words}\n"


def test_the_longest_moves_are_sent(tmp_path):
    # The two moves are exactly at the limits: 65,536 bytes, and 10,000 values with the message.
    source = bot(
        """
        def act(self, request):
            if request.id == 1:
                return {"kind": "take", "x": "a" * SIZE}
            return {"kind": "take", "x": [1] * 9_995}
        """,
        before=f"SIZE = {65_536 - AROUND}",
    )
    done = talk(tmp_path, source, hello(), act(1), act(2), END)
    assert done.types == ["ready", "action", "action"]


@pytest.mark.parametrize(
    ("line", "words"),
    [
        ("sys.exit('bye')", "SystemExit: bye"),
        ("quit()", "SystemExit: None"),
        ("raise asyncio.CancelledError", "asyncio.exceptions.CancelledError"),
    ],
)
def test_leaving_the_program_costs_only_that_move(tmp_path, line, words):
    source = bot(
        f"""
        def act(self, request):
            if request.id == 1:
                {line}
            return {{"kind": "take", "count": 1}}
        """,
        before="import asyncio, sys",
    )
    done = talk(tmp_path, source, hello(), act(1), act(2), END)
    assert (done.code, done.errors) == (0, [(1, words)])
    assert done.types == ["ready", "error", "action"]
    assert f"    {line}\n" in done.log


def test_ctrl_c_still_ends_the_bot(tmp_path):
    source = bot("def act(self, request): raise KeyboardInterrupt")
    done = talk(tmp_path, source, hello(), act(1), act(2), END)
    assert done.types == ["ready"]
    assert done.code != 0


@pytest.mark.parametrize("name", ["start", "act", "events", "end"])
def test_a_value_that_hides_a_method_ends_the_bot_at_the_start(tmp_path, name):
    source = bot(f"def __init__(self): self.{name} = []\n{TAKE_ONE}")
    done = talk(tmp_path, source, hello(), act(1))
    words = f"you stored a list in self.{name}, which is the name of a method. Use another name"
    assert (done.code, done.errors) == (1, [(None, words)])
    assert done.log == f"Your code failed in __init__().\n{words}\n"
    if name != "start":
        source = bot(f"def start(self): self.{name} = []\n{TAKE_ONE}")
        done = talk(tmp_path, source, hello(), act(1))
        assert (done.code, done.errors) == (1, [(None, words)])
        assert done.log == f"Your code failed in start().\n{words}\n"


def test_a_value_that_hides_a_method_later_is_explained(tmp_path):
    source = bot(
        """
        def act(self, request):
            if request.id == 2:
                self.act, self.end = 5, None
            else:
                self.events = {}
            return {"kind": "take", "count": 1}
        """
    )
    done = talk(tmp_path, source, hello(), act(1), event(), act(2), event(), act(3), act(4), END)
    words = "you stored {} in self.{}, which is the name of a method. Use another name"
    assert done.types == ["ready", "action", "error", "error", "action"]
    assert done.errors == [(n, words.format("a dict", "events")) for n in (2, 3)]
    done = talk(tmp_path, source, hello(), act(2), act(3), END)
    assert done.errors == [(3, words.format("an int", "act"))]
    assert words.format("a NoneType", "end") in done.log


def test_a_bot_may_change_its_own_method(tmp_path):
    source = bot(
        """
        def start(self):
            self.start = 5  # It is not called again.
            self.act = lambda request: {"kind": "take", "count": 2}
        """
        + "\n    ".join(["", *TAKE_ONE.strip().splitlines()]).replace("\n    ", "\n        ")
    )
    done = talk(tmp_path, source, hello(), act(1), END)
    assert done.actions == [{"kind": "take", "count": 2}]


def test_a_random_move_does_not_need_the_rng_of_the_bot(tmp_path):
    source = bot(
        """
        def __init__(self): self.rng = None
        def act(self, request): return request.random_action()
        """
    )
    assert talk(tmp_path, source, hello(), act(1), END).types == ["ready", "action"]


@pytest.mark.parametrize(
    "damage",
    ["sys.stderr.close()", "sys.stderr = None", "os.close(2)", "sys.stderr = io.StringIO()"],
)
def test_a_report_does_not_need_the_standard_error(tmp_path, damage):
    source = bot(
        f"""
        def act(self, request):
            if request.id == 1:
                {damage}
                return [][3]
            return {{"kind": "take", "count": 1}}
        """,
        before="import io, os, sys",
    )
    done = talk(tmp_path, source, hello(), act(1), act(2), END)
    assert done.types == ["ready", "error", "action"]
    assert "return [][3]" in done.log


def test_a_report_that_fails_does_not_end_the_bot(tmp_path):
    source = bot(
        """
        def act(self, request):
            if request.id == 1:
                traceback.TracebackException.from_exception = None
                traceback.format_exception_only = None
                return [][3]
            return {"kind": "take", "count": 1}
        """,
        before="import traceback",
    )
    done = talk(tmp_path, source, hello(), act(1), act(2), END)
    assert done.errors == [(1, "IndexError")]
    assert done.log == "Your code failed in act() in step 2.\nIndexError\n"
    assert done.types == ["ready", "error", "action"]


def test_a_bot_without_a_standard_error_plays(tmp_path):
    source = bot("def act(self, request): return [][3]", before="import os\nos.close(2)")
    done = talk(tmp_path, source, hello(), act(1), END)
    assert (done.types, done.log) == (["ready", "error"], "")


@pytest.mark.parametrize("line", ["breakpoint()", "pdb.set_trace()"])
def test_a_forgotten_debugger_costs_one_move(tmp_path, line):
    source = bot(
        f"""
        def act(self, request):
            if request.id == 1:
                {line}
            return {{"kind": "take", "count": 1}}
        """,
        before="import pdb",
    )
    done = talk(tmp_path, source, hello(), act(1), act(2), END)
    assert done.types == ["ready", "error", "action"]
    assert "During a match, no keyboard is connected." in done.log
    if line == "breakpoint()":
        assert done.errors == [(1, "EOFError: breakpoint() needs a keyboard")]
    assert "streams.py" not in done.log


def test_the_log_says_where_a_slow_start_was(tmp_path):
    source = bot("def start(self): time.sleep(1.5)\n" + TAKE_ONE, before="import time")
    clock = Clock(handshake_ms=1000, per_move_ms=20_000, bank_ms=0)
    done = talk(tmp_path, source, hello(clock), END)
    # The engine ends the bot after 1000 ms, so the report must come before that.
    assert "Timeout (0:00:00.900000)!" in done.log
    assert "in start\n" in done.log


class Live:
    """A bot that runs while the test talks to it."""

    def __init__(self, folder, source):
        (folder / "bot.py").write_text(source)
        pipe = subprocess.PIPE
        environment = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
        command = [sys.executable, "bot.py"]
        self.program = subprocess.Popen(
            command, cwd=folder, env=environment, stdin=pipe, stdout=pipe, stderr=pipe
        )
        # A bot that waits for ever would otherwise stop the tests as well.
        self.limit = threading.Timer(30, self.program.kill)
        self.limit.start()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.limit.cancel()
        self.program.kill()
        _ = self.program.wait(30)
        # Not with `communicate()`: on Windows it fails on a pipe that a test has closed.
        for pipe in (self.program.stdin, self.program.stdout, self.program.stderr):
            assert pipe is not None
            with contextlib.suppress(OSError):
                pipe.close()

    def send(self, line):
        assert self.program.stdin is not None
        self.program.stdin.write(line)
        self.program.stdin.flush()

    def ask(self, line):
        """Send a line, and read the answer."""
        assert self.program.stdout is not None
        self.send(line)
        while not (answer := self.program.stdout.readline()).strip():
            assert answer, "the bot has ended"
        return json.loads(answer)


def test_input_takes_no_message_that_comes_later(tmp_path):
    source = bot(
        """
        def act(self, request):
            if request.id == 1:
                return {"kind": input()}
            return {"kind": "take", "count": request.id}
        """
    )
    with Live(tmp_path, source) as live:
        assert live.ask(hello())["type"] == "ready"
        # Each line is sent only after the answer to the one before. If `input` were still
        # connected, it would wait here, and then take the line of the second request.
        assert live.ask(act(1))["message"].startswith("EOFError")
        assert live.ask(act(2))["action"]["count"] == 2


def test_a_bot_plays_on_when_nobody_reads_its_log(tmp_path):
    source = bot(
        """
        def act(self, request):
            if request.id == 1:
                return [][3]
            return {"kind": "take", "count": 1}
        """
    )
    with Live(tmp_path, source) as live:
        assert live.program.stderr is not None
        live.program.stderr.close()
        assert live.ask(hello())["type"] == "ready"
        assert live.ask(act(1))["type"] == "error"
        assert live.ask(act(2))["type"] == "action"


def test_a_bot_ends_quietly_when_the_engine_is_gone(tmp_path):
    with Live(tmp_path, bot(TAKE_ONE)) as live:
        assert live.ask(hello())["type"] == "ready"
        assert live.program.stdout is not None
        live.program.stdout.close()
        live.send(act(1))
        assert live.program.wait(30) == 0
        assert live.program.stderr is not None
        assert live.program.stderr.read() == b""


def test_the_log_says_that_no_message_has_come(tmp_path):
    swallows = bot(TAKE_ONE, before="input()")
    words = "Did your code read the input before run()"
    # The input is still open. So the bot waits, and writes this after a few seconds.
    with Live(tmp_path, swallows) as live:
        live.send(hello())
        assert live.program.stderr is not None
        assert words in live.program.stderr.readline().decode()
    # Here the input ends.
    assert words in talk(tmp_path, swallows, hello()).log
