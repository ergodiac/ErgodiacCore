"""`ergodiac match`, with real bots."""

import re
import sys
from pathlib import Path

import pytest

from ergodiac.cli import main
from ergodiac.cli.play import new_folder
from ergodiac.cli.summary import words
from ergodiac.core.outcome import Outcome
from ergodiac.core.replay_file import read_replay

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
    status, out, _ = play(capsys, "sealed_bid", bot("mybot", DEFAULT))
    assert status == 0
    first, me, other, *_ = out.splitlines()
    assert re.fullmatch(r"sealed_bid: 10 steps, \d+\.\d s, all_rounds_played", first)
    pattern = r"  player \d  (\w+) +score +-?\d+ +(won|lost|draw) +slowest move \d+ ms"
    found = [re.fullmatch(pattern, line) for line in (me, other)]
    assert [match and match[1] for match in found] == ["mybot", "random"]
    assert f"Replay and logs: {Path('matches/0001')}" in out
    assert "Use only bots that you trust." in out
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
        "player 0 (mybot), step {}: the bot's code failed: IndexError: list index out of range, "
    )
    assert lines == [
        start.format(0) + "so the default move was played (failure 1 of 3)",
        start.format(1) + "so the default move was played (failure 2 of 3)",
        start.format(2) + "so it forfeited (failure 3 of 3)",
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
    assert "step 2: no answer within 1500 ms, so the default move was played (failure 1" in slow[0]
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
    assert line.endswith(", so it forfeited")
    assert "Its log is empty." in out


def test_a_bot_that_does_not_start_is_no_match(folder, capsys):
    (folder / "broken.py").write_text("import nunpy\n")
    status, out, _ = play(capsys, "take_stones", "broken.py")
    assert status == 1
    assert "no result" in out
    assert "player 0 (broken) did not start: " in out
    assert 'File "broken.py", line 1' in out
    assert "No module named 'nunpy'" in out


def test_a_game_with_its_own_rule_says_so(bot, games, capsys):
    status, out, _ = play(capsys, f"{games}:Fines", bot("mybot", *FAILS))
    assert status == 0
    assert "and the rules of the game say what that costs" in out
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
