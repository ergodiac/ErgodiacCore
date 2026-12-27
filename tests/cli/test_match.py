"""`ergodiac match`, with real bots."""

import re
import sys
import tempfile
from functools import partial
from pathlib import Path

import pytest

from ergodiac.cli import main
from ergodiac.cli import play as playing
from ergodiac.cli.play import new_folder
from ergodiac.cli.summary import words
from ergodiac.core.clock import Clock
from ergodiac.core.outcome import Outcome
from ergodiac.core.replay_file import read_replay
from ergodiac.engine import MatchRequest

pytestmark = pytest.mark.usefixtures("folder", "allowance")

DEFAULT = "return request.default"
FAILS = ("print('thinking →')", "[1, 2][5]")

FINES = '''
import kuhn_poker_copy as small
from ergodiac.core.env import Properties


class Fines(small.KuhnPoker):
    """A game with its own rule: a failure costs a chip and folds, or checks."""

    properties = Properties(
        name="fines", rules_version=1, min_players=2, max_players=2, handles_faults=True
    )

    def apply(self, turn):
        for seat in turn.faults:
            self.chips[seat] -= 1
            turn = type(turn)(actions={seat: {"kind": "fold"}})
        super().apply(turn)


class Breaks(small.KuhnPoker):
    def apply(self, turn):
        raise RuntimeError("the table fell over")
'''


@pytest.fixture
def games(folder, monkeypatch):
    example = Path(__file__).parents[2] / "examples/kuhn_poker.py"
    (folder / "kuhn_poker_copy.py").write_text(example.read_text("utf-8"), encoding="utf-8")
    (folder / "odd_games.py").write_text(FINES, encoding="utf-8")
    monkeypatch.setattr(sys, "path", [*sys.path])
    yield "odd_games.py"
    for name in ("odd_games", "kuhn_poker_copy"):
        sys.modules.pop(name, None)


def play(capsys, *arguments):
    status = main(["match", *arguments])
    out, err = capsys.readouterr()
    return status, out, err


def test_a_match_against_the_random_bot(bot, capsys):
    status, out, err = play(capsys, "sealed_bid", bot("mybot", DEFAULT))
    assert status == 0
    first, me, other, *_ = out.splitlines()
    assert re.fullmatch(r"sealed_bid: 10 steps, \d+\.\d s, all_rounds_played", first)
    pattern = r"  player \d  (\w+) +score +-?\d+ +(won|lost|draw) +slowest move \d+ ms"
    found = [re.fullmatch(pattern, line) for line in (me, other)]
    assert [match and match[1] for match in found] == ["mybot", "random"]
    assert f"Replay and logs: {Path('matches/0001')}" in out
    assert err.count("Use only bots that you trust.") == 1
    names = ["bot0.jsonl", "bot0.log", "bot1.jsonl", "bot1.log", "replay.jsonl"]
    assert sorted(path.name for path in Path("matches/0001").iterdir()) == names
    replay = read_replay(Path("matches/0001/replay.jsonl"))
    assert replay.header is not None
    assert [player.name for player in replay.header.players] == ["mybot", "random"]


@pytest.mark.parametrize("game", ["kuhn_poker", "sealed_bid", "take_stones"])
def test_a_new_bot_plays_every_small_game(game, capsys):
    assert main(["new", "mybot", "--game", game]) == 0
    status, out, _ = play(capsys, game, "mybot")
    assert status == 0
    assert "step " not in out  # No failure is reported.


def test_bots_can_be_files_and_take_any_seat(bot, folder, capsys):
    source = Path(bot("mybot", DEFAULT), "bot.py").read_text("utf-8")
    (folder / "lone.py").write_text(source)
    (folder / "random.log").write_text("not a bot")
    _, out, _ = play(capsys, "take_stones", "random", "lone.py")
    assert "player 0  random" in out
    assert "player 1  lone " in out
    _, out, _ = play(capsys, "take_stones", "mybot/bot.py", "./mybot")
    assert "player 0  mybot" in out
    assert "player 1  mybot" in out
    assert not (folder / "__pycache__").exists()


def test_an_error_names_player_step_and_cause(bot, capsys):
    status, out, _ = play(capsys, "sealed_bid", bot("mybot", *FAILS))
    assert status == 0
    lines = [line for line in out.splitlines() if line.startswith("player 0 (mybot)")]
    start = (
        "player 0 (mybot), step {}: the bot's code failed: IndexError: list index out of range. "
    )
    assert lines == [
        start.format(0) + "The default move was played (failure 1 of 3).",
        start.format(1) + "The default move was played (failure 2 of 3).",
        start.format(2) + "It forfeited (failure 3 of 3).",
    ]
    assert f'File "{Path("mybot/bot.py")}", line 7, in act' in out
    assert out.count("Traceback") == 1
    assert "lost, forfeit" in out
    assert "thinking →" in Path("matches/0001/bot0.log").read_text("utf-8")


def test_an_illegal_move_is_explained(bot, capsys):
    name = bot("mybot", "return {'kind': 'bid', 'points': 6 if request.step == 2 else 0}")
    _, out, _ = play(capsys, "sealed_bid", "random", name)
    [line] = [line for line in out.splitlines() if line.startswith("player 1 (mybot)")]
    assert "step 2: illegal move: points is outside 0 to 5" in line
    assert "(failure 1 of 3)" in line


def test_a_slow_bot_is_told_the_limit(bot, allowance, capsys):
    allowance(1500)
    lines = ("import time", "time.sleep(4 if request.step == 2 else 0)", DEFAULT)
    _, out, _ = play(capsys, "sealed_bid", bot("mybot", *lines))
    slow = [line for line in out.splitlines() if line.startswith("player 0 (mybot)")]
    assert "step 2: no answer within 1500 ms. The default move was played (failure 1" in slow[0]
    # The next one is missed because of the same answer, so it may not count.
    assert "step 3: no answer within 1500 ms" in slow[1]
    assert "failure" not in slow[1]
    assert f'File "{Path("mybot/bot.py")}", line 7 in act' in out
    assert "loop.py" not in out  # The lines of the SDK would only distract.


def test_a_bot_that_stops_forfeits_and_is_reported_once(bot, capsys):
    lines = ("import os", "os._exit(3) if request.step == 2 else None", DEFAULT)
    status, out, _ = play(capsys, "sealed_bid", bot("mybot", *lines))
    assert status == 0
    [line] = [line for line in out.splitlines() if line.startswith("player 0 (mybot)")]
    assert "step 2: the bot stopped: " in line
    assert line.endswith(". It forfeited.")
    assert "Its log is empty." in out


def test_a_bot_that_does_not_start_is_no_match(folder, capsys):
    (folder / "broken.py").write_text("import nunpy\n")
    status, out, _ = play(capsys, "take_stones", "broken.py")
    assert status == 1
    assert "no result" in out
    assert "player 0 (broken) did not start: " in out
    assert 'File "broken.py", line 1' in out
    assert "No module named 'nunpy'" in out


@pytest.mark.skipif(sys.platform == "win32", reason="links need a permission on Windows")
def test_a_temporary_folder_behind_a_link_is_not_shown(folder, tmp_path, monkeypatch, capsys):
    # As on macOS, where /var is a link, and is also a part of its real path, /private/var.
    link = tmp_path / "var"
    real = tmp_path / f"private{link}"
    real.mkdir(parents=True)
    link.symlink_to(real)
    monkeypatch.setattr(tempfile, "tempdir", str(link))
    (folder / "broken.py").write_text("import nunpy\n")
    _, out, _ = play(capsys, "take_stones", "broken.py")
    assert 'File "broken.py", line 1' in out


def test_a_game_with_its_own_rule_says_so(bot, games, capsys):
    status, out, _ = play(capsys, f"{games}:Fines", bot("mybot", *FAILS))
    assert status == 0
    assert ". The rules of the game say what that costs." in out
    assert "of 3" not in out
    assert "default move" not in out
    assert re.search(r"player 0 \(mybot\) failed \d+ more times", out)


def test_a_game_that_fails_is_not_the_bots_fault(bot, games, capsys):
    status, out, _ = play(capsys, f"{games}:Breaks", bot("mybot", DEFAULT))
    assert status == 1
    assert "the table fell over" in out
    assert "player 0 (mybot)" not in out
    # It is also shown if a bot has failed before.
    _, out, _ = play(capsys, f"{games}:Breaks", bot("bad", *FAILS), "bad")
    assert "the table fell over" in out
    assert "(bad), step 0: the bot's code failed" in out


@pytest.mark.parametrize(
    ("arguments", "words"),
    [
        (["chess", "mybot"], "no game called 'chess'"),
        (["take_stones", "nobody"], "there is no bot 'nobody' here"),
        (["take_stones", "empty"], "the folder empty has no bot.py"),
        (["take_stones", "mybot", "mybot", "mybot"], "at most 2 players, not 3"),
        (["take_stones", "random.py"], "hides Python's own module random"),
        (["take_stones", "hides"], "hides Python's own module json"),
        (["take_stones", "notes.txt"], "there is no bot 'notes.txt' here"),
    ],
)
def test_a_mistake_in_the_command_leaves_nothing(arguments, words, bot, folder, capsys):
    bot("mybot", DEFAULT)
    bot("hides", DEFAULT)
    (folder / "empty").mkdir()
    for name in ("random.py", "hides/json.py", "notes.txt"):
        (folder / name).write_text("")
    status, _, err = play(capsys, *arguments)
    assert status == 2
    assert words in err
    assert not (folder / "matches").exists()


def test_the_log_cannot_change_the_terminal(bot, capsys):
    _, out, _ = play(capsys, "sealed_bid", bot("mybot", r"raise ValueError('\x1b[31mred')"))
    assert "\x1b" not in out
    assert "[31mred" in out


def test_folders_are_numbered(folder):
    parent = folder / "matches"
    assert [new_folder(parent).name for _ in range(2)] == ["0001", "0002"]
    (parent / "0041").mkdir()
    (parent / "notes").mkdir()
    assert new_folder(parent).name == "0042"


def test_a_folder_that_another_match_has_just_taken_is_left_alone(folder, monkeypatch):
    parent = folder / "matches"
    taken = new_folder(parent)
    monkeypatch.setattr(Path, "iterdir", lambda path: iter(()))  # It was not there yet.
    assert new_folder(parent).name == "0002"
    assert taken.name == "0001"


def test_a_file_in_the_place_of_the_folder_is_named(bot, folder, capsys):
    (folder / "matches").write_text("mine")
    status, _, err = play(capsys, "take_stones", bot("mybot", DEFAULT))
    assert status == 2
    assert "matches is a file" in err
    assert (folder / "matches").read_text() == "mine"


@pytest.mark.parametrize(
    ("fields", "higher", "expected"),
    [
        ({"scores": (3, 1)}, True, ["won", "lost"]),
        ({"scores": (3, 1)}, False, ["lost", "won"]),
        ({"scores": (2, 2)}, True, ["draw", "draw"]),
        ({"scores": (2, 2), "ranks": (2, 1)}, True, ["lost", "won"]),
        ({"scores": (5, 9, 9, 1)}, True, ["place 3", *["shared first place"] * 2, "place 4"]),
        ({"scores": (0, 1), "forfeits": (0,)}, True, ["lost, forfeit", "won"]),
        ({"scores": (4,)}, True, ["finished"]),
    ],
)
def test_the_word_for_each_result(fields, higher, expected):
    outcome = Outcome(reason="done", **fields)
    assert words(outcome, higher_wins=higher) == expected


def report_of(out, seat):
    return [line for line in out.splitlines() if line.startswith(f"player {seat} (")]


def test_the_bot_of_a_folder_can_import_its_files(bot, folder, capsys):
    name = bot("mybot", "import helper", DEFAULT)
    (folder / name / "helper.py").write_text("")
    for place in (name, f"{name}/bot.py"):
        _, out, _ = play(capsys, "take_stones", place)
        assert not report_of(out, 0)


@pytest.mark.parametrize("beside", ["helper.py", "helper"])
def test_a_single_file_that_needs_another_one_is_explained(beside, folder, capsys):
    (folder / "lone.py").write_text("import helper\n")
    (folder / beside).mkdir()
    _, out, _ = play(capsys, "take_stones", "lone.py")
    assert f"What to do: Only lone.py was copied for the match, without {beside}. " in out
    (folder / "other.py").write_text("import nunpy\n")
    _, out, _ = play(capsys, "take_stones", "other.py")
    assert "What to do" not in out


@pytest.mark.parametrize(
    ("line", "better"),
    [
        ("from . import helper", "import helper"),
        ("from .helper import best", "from helper import best"),
    ],
)
def test_a_relative_import_is_explained(line, better, bot, capsys):
    _, out, _ = play(capsys, "take_stones", bot("mybot", line, DEFAULT))
    assert f"What to do: Write {better} instead of {line}." in out


def test_a_bot_that_plays_no_match_is_told_why(bot, folder, monkeypatch, capsys):
    (folder / "nothing.py").write_text("class MyBot: pass\n")
    _, out, _ = play(capsys, "take_stones", "nothing.py")
    [line] = report_of(out, 0)
    assert "did not start: it ended at once, without playing. Does nothing.py end with" in line
    assert line.endswith(" run(MyBot)? There was no match.")
    name = bot("mybot", "pass", "", "def start(self):", "    len(5)")
    source = (
        (folder / name / "bot.py").read_text("utf-8").replace("        def start", "    def start")
    )
    (folder / name / "bot.py").write_text(source, encoding="utf-8")
    _, out, _ = play(capsys, "take_stones", name)
    assert "did not start: start() failed: TypeError: object of type 'int' has no len()." in out
    (folder / "late.py").write_text("import time\ntime.sleep(60)\n")
    clock = Clock(handshake_ms=1500, per_move_ms=1000, bank_ms=0)
    monkeypatch.setattr(playing, "MatchRequest", partial(MatchRequest, clock=clock))
    _, out, _ = play(capsys, "take_stones", "late.py")
    assert "did not start: it was not ready within 1.5 seconds. There was no match." in out


def test_a_bot_that_never_answers_misses_ten_requests(bot, allowance, capsys):
    allowance(100)
    _, out, _ = play(capsys, "sealed_bid", bot("mybot", "import time", "time.sleep(60)"))
    assert re.search(r"player 0  mybot .* no answer in time\n", out)
    assert "no answer within 100 ms. It forfeited, because it missed 10 requests in a row." in out


def test_a_bot_that_has_stopped_is_reported_once_in_any_game(bot, games, capsys):
    _, out, _ = play(capsys, f"{games}:Fines", bot("mybot", "import os", "os._exit(3)"))
    assert len(report_of(out, 0)) == 1


def test_text_of_a_bot_is_safe_wherever_it_is_shown(bot, folder, capsys):
    bad = "\N{RIGHT-TO-LEFT OVERRIDE}\N{LINE SEPARATOR}"
    name = bot("mybot", f"raise ValueError({bad!a})")
    _, out, _ = play(capsys, "sealed_bid", name)
    assert not set(bad) & set(out)
    assert r"ValueError: \u202e" in out
    assert playing._cause("invalid", bad, 1) == r"illegal move: \u202e\u2028"
    (folder / name).rename(folder / f"my{bad}bot")
    _, out, _ = play(capsys, "sealed_bid", f"my{bad}bot", "--matches", "2")
    assert not set(bad) & set(out)
    _, out, _ = play(capsys, "sealed_bid", f"my{bad}bot")
    assert not set(bad) & set(out)


def test_long_logs_are_cut(bot, capsys):
    name = bot("mybot", "print('x' * 5000)", "print('y\\n' * 600000)", DEFAULT)
    _, out, _ = play(capsys, "take_stones", name, "--show-log")
    assert f"{'x' * 300}... (5000 characters)\n" in out
    assert "x" * 301 not in out
    assert "(The log was cut off here, after 1,048,576 bytes.)" in out


def test_only_the_lines_of_the_bot_are_shown(folder, allowance, capsys):
    (folder / "lone.py").write_text("from ergodiac.sdk import run\n\nrun(5)\n")
    _, out, _ = play(capsys, "take_stones", "lone.py")
    assert 'File "lone.py", line 3, in <module>\n      run(5)\n' in out
    assert "raise " not in out


def test_a_report_need_not_start_its_line(bot, allowance, capsys):
    allowance(500)
    lines = ("print('z' * 400, end='', flush=True)", "import time", "time.sleep(60)")
    _, out, _ = play(capsys, "sealed_bid", bot("mübot", *lines))
    assert "From its log:\n  Timeout (0:00:00.5" in out
    assert f'File "{Path("mübot/bot.py")}", line 8 in act' in out


def test_the_whole_log_is_named_if_only_a_part_is_shown(bot, capsys):
    lines = ("print('x\\n' * 30)", "import os", "os._exit(3)")
    _, out, _ = play(capsys, "sealed_bid", bot("mybot", *lines))
    assert out.count("  x\n") < 30
    assert f"All of it is in {Path('matches/0001/bot0.log')}\n" in out
