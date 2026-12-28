"""A game of a ladder has a process of its own, so whatever happens there, the ladder goes on."""

import gzip

import pytest

from ergodiac.cli.ladder_game import Task, play_apart
from ergodiac.cli.problem import Problem
from ergodiac.core.clock import Clock
from ergodiac.engine import BotEntry, MatchRequest

CLOCK = Clock(handshake_ms=60_000, per_move_ms=60_000, bank_ms=0)
GAME = """
import os, time
from ergodiac.games.take_stones import TakeStones

class Odd(TakeStones):
    def apply(self, turn):
        {}
"""


@pytest.fixture
def task(bot, folder):
    """Return a function that describes a game between two bots."""

    def make(game="take_stones"):
        for name in ("a", "b"):
            bot(name, 'return {"type": "take", "count": 1}')
        bots = tuple(BotEntry(name=name, folder=folder / name) for name in ("a", "b"))
        (folder / "game").mkdir()
        request = MatchRequest(bots=bots, match_id="this one", clock=CLOCK)
        return Task(game=game, config={"stones": 3}, request=request, folder=folder / "game")

    return make


@pytest.fixture
def odd_game(folder):
    """Return a function that writes a game with a mistake."""

    def write(line):
        (folder / "odd.py").write_text(GAME.format(line), encoding="utf-8")
        return "odd.py:Odd"

    return write


def test_a_game_leaves_small_files(task, folder):
    replay, result = play_apart(task(), 120)
    assert result.status == "completed"
    assert replay is not None
    assert replay.header is not None
    assert replay.header.match_id == "this one"
    names = sorted(file.name for file in (folder / "game").iterdir())
    assert names == ["bot0.jsonl.gz", "bot0.log", "bot1.jsonl.gz", "bot1.log", "replay.jsonl.gz"]
    first = gzip.decompress((folder / "game" / "replay.jsonl.gz").read_bytes()).splitlines()[0]
    assert b"this one" in first


def test_a_game_that_never_ends_is_stopped(task, odd_game):
    _, result = play_apart(task(odd_game("time.sleep(600)")), 1)
    assert (result.status, [fault.code for fault in result.faults]) == ("void", ["game_error"])
    assert result.faults[0].seat is None
    assert result.notes == ("the game was stopped, as it took more than 1 s",)


def test_a_process_that_ends_early_is_a_fault_of_the_computer(task, odd_game):
    line = "os.write(2, b'no more memory'); os._exit(9)"
    _, result = play_apart(task(odd_game(line)), 120)
    assert (result.status, [fault.code for fault in result.faults]) == ("void", ["host_fault"])
    assert "no more memory" in result.notes[0]


def test_a_bot_that_does_not_start_is_blamed(task):
    made = task()
    (made.request.bots[1].folder / "bot.py").write_text("raise SystemExit(3)")
    _, result = play_apart(made, 120)
    assert result.status == "void"
    assert [fault.seat for fault in result.faults] == [1]


def test_a_game_that_cannot_be_tried_is_a_problem(task):
    with pytest.raises(Problem, match="there is no game called 'chess'"):
        play_apart(task("chess"), 120)
