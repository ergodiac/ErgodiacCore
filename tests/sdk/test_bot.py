"""What the author of a bot can rely on. Each test starts a real bot program."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from take_stones import TakeStones
from talk import CLOCK, END, act, bot, changed, event, hello, talk

import ergodiac.sdk
from ergodiac.core.local import connect
from ergodiac.engine import BotEntry, MatchRequest, run_match
from ergodiac.engine.supervisor import PlainLauncher
from ergodiac.sdk import Bot, run

TAKE_ONE = """
def act(self, request):
    return {"kind": "take", "count": 1}
"""


def test_a_whole_match_in_messages(tmp_path):
    source = bot(
        """
        def __init__(self):
            self.seen = [self.info["seat"], self.info["config"]["stones"]]

        def start(self):
            self.seen.append("start")

        def act(self, request):
            print(request)
            self.seen.append(request.observation["stones"])
            rule = request.legal[0]["fields"]["count"]
            return {"kind": "take", "count": rule["max"]}

        def events(self, events):
            self.seen += [(event["kind"], event["payload"]["count"]) for event in events]

        def end(self, result):
            print(self.seen, result["score"], result["reason"])
        """
    )
    first = changed(act(1, stones=9), default={"kind": "take", "count": 1})
    done = talk(tmp_path, source, hello(), first, event(count=2), act(2, stones=4), END)
    assert done.code == 0
    sdk = f"python/{ergodiac.sdk.__version__}"
    assert done.messages[0] == {"type": "ready", "name": "MyBot", "sdk": sdk}
    assert done.types == ["ready", "action", "action"]
    assert done.actions == [{"kind": "take", "count": 3}] * 2
    log = done.log.splitlines()
    assert "time_ms=20000, bank_ms=0, default={'kind': 'take', 'count': 1}, phase='take'" in log[0]
    assert "default=None, phase='take', step=4, id=2)" in log[1]
    assert log[2:] == ["[1, 15, 'start', 9, ('taken', 2), 4] 1.0 last_stone"]


def test_the_seed_of_the_bot_gives_its_random_numbers(tmp_path):
    source = bot("def act(self, request): return {'kind': 'x', 'n': self.rng.randint(0, 10**9)}")
    lines = [act(1), act(2), END]
    first, again = (talk(tmp_path, source, hello(), *lines).actions for _ in range(2))
    other = talk(tmp_path, source, hello(seed="5b" * 32), *lines).actions
    assert first == again != other


def test_print_never_reaches_the_engine(tmp_path):
    source = bot(
        """
        def __init__(self):
            print("in the constructor")

        def start(self):
            print("in start", flush=True)

        def act(self, request):
            print("in act \\u2192")
            os.write(1, b"past Python\\n")
            subprocess.run([sys.executable, "-c", "print('in a child')"], check=True)
            return {"kind": "take", "count": 1}

        def events(self, events):
            sys.__stdout__.write("in events\\n")

        def end(self, result):
            print("in end", end="")
        """,
        before="import os, subprocess, sys\nprint('before run')",
    )
    done = talk(tmp_path, source, hello(), act(1), event(), END, encoding="cp1252")
    assert done.types == ["ready", "action"]
    assert done.log.splitlines() == [
        "before run",
        "in the constructor",
        "in start",
        "in act \u2192",
        "past Python",
        "in a child",
        "in events",
        "in end",
    ]


def test_a_line_begun_before_run_does_not_spoil_the_first_message(tmp_path):
    source = bot(TAKE_ONE, before="print('loading ...', end='', flush=True)")
    done = talk(tmp_path, source, hello(), act(1), END)
    assert done.types == ["ready", "action"]


def test_input_fails_at_once_and_takes_no_message(tmp_path):
    source = bot(
        """
        def act(self, request):
            if request.id == 1:
                return {"kind": input()}
            return {"kind": "take", "count": request.id}
        """
    )
    done = talk(tmp_path, source, hello(), act(1), act(2), act(3), END)
    assert done.errors == [(1, "EOFError: EOF when reading a line")]
    assert [action["count"] for action in done.actions] == [2, 3]
    assert 'return {"kind": input()}' in done.log


def test_what_a_newer_engine_adds_is_ignored(tmp_path):
    source = bot(
        """
        def act(self, request):
            [known] = [e for e in request.legal if e["kind"] == "take"]
            return {"kind": known["kind"], "count": 1}
        """
    )
    news = b'{"type":"news","text":"hello"}\n'
    new_rule = [{"kind": "new", "fields": {"x": {"unheard": 1}}}, {"kind": "take", "extra": 1}]
    done = talk(
        tmp_path,
        source,
        news,
        changed(hello(), extra={"a": 1}),
        news,
        changed(event("ergodiac.new"), extra=1),
        changed(act(1), extra=1, legal=new_rule),
    )
    # The input closes here without `end`.
    assert (done.code, done.log) == (0, "The engine says ergodiac.new: {}\n")
    assert done.actions == [{"kind": "take", "count": 1}]


def test_another_protocol_is_refused(tmp_path):
    done = talk(tmp_path, bot(TAKE_ONE), hello(protocol=2))
    assert (done.code, done.errors) == (1, [(None, "this bot speaks protocol 1 only")])


def test_an_error_in_act_costs_only_that_move(tmp_path):
    source = bot(
        """
        def act(self, request):
            if request.id == 1:
                return {"kind": "take", "count": [1, 2][5]}
            if request.id == 2:
                raise ValueError("\\ud800" + "x" * 2000)
            return {"kind": "take", "count": 1}
        """
    )
    done = talk(tmp_path, source, hello(), act(1), act(2), act(3), END)
    assert done.types == ["ready", "error", "error", "action"]
    (first, second), (third, fourth) = done.errors
    assert (first, second, third) == (1, "IndexError: list index out of range", 2)
    assert fourth.startswith("ValueError: \\ud800xxx")
    assert len(fourth) == 1000
    assert "Your code failed in act() in step 2.\n" in done.log
    assert 'return {"kind": "take", "count": [1, 2][5]}' in done.log


def test_an_error_in_events_costs_the_next_move(tmp_path):
    source = bot(
        """
        def act(self, request):
            return {"kind": "take", "count": 1}

        def events(self, events):
            self.stones -= events[0]["payload"]["count"]
        """
    )
    twice = (event(count=1), event(count=1))
    done = talk(tmp_path, source, hello(), act(1), *twice, act(2), act(3), END)
    assert done.types == ["ready", "action", "error", "action"]
    assert done.errors == [(2, "AttributeError: 'MyBot' object has no attribute 'stones'")]
    assert done.log.count("Your code failed in events().\n") == 2


@pytest.mark.parametrize("method", ["__init__", "start"])
def test_a_bot_that_fails_at_the_start_says_so_and_stops(tmp_path, method):
    source = bot(f"def {method}(self): self.info['config']['cards']\n{TAKE_ONE}")
    done = talk(tmp_path, source, hello(), act(1))
    assert (done.code, done.errors) == (1, [(None, "KeyError: 'cards'")])
    assert f"Your code failed in {method}().\n" in done.log


def test_an_error_in_end_goes_to_the_log(tmp_path):
    done = talk(tmp_path, bot(f"def end(self, result): 1 / 0\n{TAKE_ONE}"), hello(), act(1), END)
    assert (done.code, done.types) == (1, ["ready", "action"])
    assert "Your code failed in end().\n" in done.log


class NoAct(Bot):
    pass


@pytest.mark.parametrize(
    ("given", "words"),
    [
        (NoAct(), "run() needs the class and not an object: run(NoAct), not run(NoAct())"),
        (dict, "the class dict must inherit from Bot: class dict(Bot)"),
        (NoAct, "the class NoAct needs a method: def act(self, request)"),
    ],
)
def test_run_explains_what_it_needs(given, words):
    with pytest.raises(TypeError) as caught:
        run(given)
    assert str(caught.value) == words


def test_the_library_works_from_a_copied_folder(tmp_path):
    source = Path(ergodiac.sdk.__file__).parent
    shutil.copytree(source, tmp_path / "ergodiac" / "sdk")
    code = "import ergodiac.sdk as sdk; print(sdk.__file__, sdk.__version__)"
    # With -S, Python does not see any installed package.
    command = [sys.executable, "-S", "-c", code]
    done = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True, check=True)
    assert done.stdout.startswith(str(tmp_path))
    assert done.stdout.endswith("unknown\n")


def test_a_bot_with_the_sdk_wins_a_match(tmp_path):
    clever = """
    def act(self, request):
        print("stones:", request.observation["stones"])
        return {"kind": "take", "count": request.observation["stones"] % 4 or 1}
    """
    for name, methods in {"clever": clever, "simple": TAKE_ONE}.items():
        (tmp_path / name).mkdir()
        (tmp_path / name / "bot.py").write_text(bot(methods))
    bots = tuple(BotEntry(name=name, folder=tmp_path / name) for name in ("clever", "simple"))
    logs = tmp_path / "logs"
    logs.mkdir()
    report = run_match(
        MatchRequest(bots=bots, clock=CLOCK),
        connect(TakeStones, {"stones": 21}),
        tmp_path / "match.jsonl",
        # Behind the fence, a bot does not see the packages of this Python.
        launcher=PlainLauncher(),
        author_files=logs,
    )
    assert (report.result.status, report.result.notes) == ("completed", ())
    assert report.result.outcome is not None
    assert report.result.outcome.scores == (1, 0)
    assert (logs / "bot0.log").read_text().startswith("stones: 2")
