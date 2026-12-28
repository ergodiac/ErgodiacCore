"""A whole ladder in a file: rounds, faults, pauses, and what is left after an interruption."""

import sqlite3
from collections import Counter
from dataclasses import replace
from pathlib import Path
from random import Random
from typing import Any

import pytest
from made import entry, version

from ergodiac.core.outcome import Outcome
from ergodiac.core.replay import Fault, Result
from ergodiac.engine.ladder import (
    GameResult,
    Ladder,
    LadderError,
    LadderRules,
    LadderStore,
    NextGame,
    Player,
)

type Fate = tuple[int | None, str]
"""A fault that ends a game: the seat, if a bot is to blame, and the code."""


def result(planned: NextGame, fate: Fate | None = None, tag: str = "") -> GameResult:
    """Play a game in which the entry whose name comes first in the alphabet always wins."""
    order = sorted(planned.seats)
    ranks = tuple(order.index(name) + 1 for name in planned.seats)
    ended = (
        Result(
            status="completed",
            outcome=Outcome(scores=(0,) * len(ranks), ranks=ranks, reason="over"),
        )
        if fate is None
        else Result(status="void", outcome=None, faults=(Fault(seat=fate[0], code=fate[1]),))
    )
    return GameResult(
        match_id=f"{planned.block}-{planned.game}{tag}",
        round=planned.round,
        block=planned.block,
        game=planned.game,
        players=tuple(Player(entry=name, version=version(1)) for name in planned.seats),
        rules_version=1,
        higher_score_wins=True,
        result=ended,
    )


_opened: list[LadderStore] = []


@pytest.fixture(autouse=True)
def close_all():
    yield
    while _opened:
        _opened.pop().close()


def opened(file: Path, game: str = "kaboom", players: int = 2) -> LadderStore:
    """Open the file of a ladder. It is closed at the end of the test."""
    _opened.append(LadderStore(file, game, players))
    return _opened[-1]


def start(file: Path, names: str, players: int = 2, rules: LadderRules | None = None) -> Ladder:
    """Open a ladder with one entry for each letter."""
    store = opened(file, players=players)
    for name in names:
        store.put_entry(entry(name))
    return Ladder(store, rules or LadderRules())


def upcoming(ladder: Ladder) -> NextGame:
    planned = ladder.next()
    assert planned is not None
    return planned


@pytest.fixture
def file(tmp_path: Path) -> Path:
    return tmp_path / "ladder.sqlite"


def test_a_round_gives_everybody_every_seat(file: Path):
    ladder = start(file, "abcdef", players=3)

    planned = [upcoming(ladder)]
    ladder.add(result(planned[0]))
    while (following := upcoming(ladder)).round == 1:
        planned.append(following)
        ladder.add(result(following))

    assert [(one.block, one.game) for one in planned] == [(b, g) for b in (1, 2) for g in range(3)]
    seats = Counter((name, seat) for one in planned for seat, name in enumerate(one.seats))
    assert seats == Counter((name, seat) for name in "abcdef" for seat in range(3))
    assert ladder.leaderboard()[0].games == 3


def test_the_same_game_comes_next_until_it_has_a_result(file: Path):
    ladder = start(file, "abcd")
    first = upcoming(ladder)

    ladder.store.close()
    again = Ladder(opened(file), LadderRules())

    assert upcoming(again) == first
    again.add(result(first))
    assert (upcoming(again).block, upcoming(again).game) == (1, 1)


def test_a_ladder_that_is_interrupted_all_the_time_loses_and_doubles_nothing(file: Path):
    rng = Random(1)  # noqa: S311  # reason: it plays a game
    fates: list[Fate | None] = [None, None, None, (0, "crash"), (None, "host_fault")]
    fates.append((None, "game_error"))
    known: list[str] = []
    ladder = start(file, "abcdefg", players=3)
    for number in range(150):
        planned = upcoming(ladder)
        if rng.random() < 0.3:  # Killed before the result was kept.
            ladder = Ladder(opened(file, players=3), LadderRules())
            assert ladder.next() == planned
        game = result(planned, rng.choice(fates), tag=f"-{number}")
        ladder.add(game)
        known.append(game.match_id)
        for name in "abcdefg":  # Nobody stays paused in this test.
            ladder.resume(name)

    games = opened(file, players=3).games()
    assert [game.match_id for game in games] == known
    counted = Counter((game.block, game.game) for game in games if not game.host_failed)
    assert max(counted.values()) == 1


def test_a_failed_start_ends_the_block(file: Path):
    ladder = start(file, "abcd")
    first = upcoming(ladder)

    ladder.add(result(first, (1, "timeout")))

    assert (upcoming(ladder).block, upcoming(ladder).game) == (2, 0)
    board = {line.entry.name: line.games for line in ladder.leaderboard()}
    assert board == {first.seats[1]: 1}


def test_a_fault_of_the_computer_repeats_the_game(file: Path):
    ladder = start(file, "ab", rules=LadderRules(repeats=2))

    for attempt in range(3):
        planned = upcoming(ladder)
        assert planned.game == 0
        ladder.add(result(planned, (None, "host_fault"), tag=f"-{attempt}"))

    assert upcoming(ladder).game == 1


def test_a_fault_of_the_game_does_not(file: Path):
    ladder = start(file, "ab")

    ladder.add(result(upcoming(ladder), (None, "game_error")))

    assert upcoming(ladder).game == 1
    assert ladder.leaderboard() == ()


def test_a_bot_that_does_not_start_is_paused_and_can_come_back(file: Path):
    ladder = start(file, "abc", rules=LadderRules(failed_in_a_row=2))

    paused: list[tuple[str, ...]] = []
    while not any(paused):
        planned = upcoming(ladder)
        fate = (planned.seats.index("c"), "crash") if "c" in planned.seats else None
        paused.append(ladder.add(result(planned, fate)))

    assert paused[-1] == ("c",)
    line = next(line for line in ladder.leaderboard() if line.entry.name == "c")
    assert (line.entry.paused, line.games, line.rating.value) == (True, 2, 0)
    for _ in range(8):
        planned = upcoming(ladder)
        assert "c" not in planned.seats
        ladder.add(result(planned))
    ladder.resume("c")
    # The failures before that are forgotten, so one more is not enough.
    while "c" not in (planned := upcoming(ladder)).seats:
        ladder.add(result(planned))
    assert ladder.add(result(planned, (planned.seats.index("c"), "crash"))) == ()


def test_an_entry_that_leaves_ends_its_block(file: Path):
    ladder = start(file, "abcd")
    first = upcoming(ladder)

    ladder.store.put_entry(entry(first.seats[0], gone=True))

    assert upcoming(ladder).block == 2


def test_no_game_without_enough_entries(file: Path):
    assert start(file, "abc", players=4).next() is None


# The file.


def test_two_programs_cannot_keep_the_same_game_twice(file: Path):
    one, two = start(file, "ab"), start(file, "ab")
    planned = upcoming(one)
    assert two.next() == planned
    one.add(result(planned, tag="-one"))

    with pytest.raises(LadderError, match="has a result already"):
        two.add(result(planned, tag="-two"))
    with pytest.raises(LadderError, match="not the next one"):
        two.store.plan(1, [("a", "b")])
    assert len(one.store.games()) == 1


def test_a_result_needs_its_block(file: Path):
    ladder = start(file, "ab")

    with pytest.raises(LadderError, match="block is unknown"):
        ladder.add(result(NextGame(1, 7, 0, ("a", "b"))))


@pytest.mark.parametrize(("game", "players"), [("chess", 2), ("kaboom", 3)])
def test_a_file_belongs_to_one_ladder(file: Path, game: str, players: int):
    start(file, "ab").store.close()

    with pytest.raises(LadderError, match="belongs to a ladder of kaboom with 2 players"):
        _ = opened(file, game, players)


def test_another_file_is_not_touched(file: Path):
    _ = file.write_bytes(b"a letter to my aunt, which is longer than a header" * 10)
    before = file.read_bytes()

    with pytest.raises(LadderError, match="not the file of a ladder"):
        _ = opened(file)
    assert file.read_bytes() == before


def test_another_database_is_not_touched(file: Path):
    with sqlite3.connect(file) as other:
        _ = other.execute("CREATE TABLE aunts (name TEXT)")
    other.close()

    with pytest.raises(LadderError, match="not the file of a ladder"):
        _ = opened(file)


@pytest.mark.parametrize(
    "change",
    [
        {"round": 2},
        {"block": 2},
        {"game": 1},
        {"game": 77},
        {"seats": ("a", "a")},
        {"seats": ("a", "z")},
        {"seats": ("a", "b", "c")},
    ],
)
def test_only_a_planned_game_is_kept(file: Path, change: dict[str, Any]):
    ladder = start(file, "ab")
    planned = ladder.next()
    assert planned is not None
    with pytest.raises(LadderError, match=r"is unknown|is not planned"):
        ladder.add(result(replace(planned, **change)))
    assert not ladder.store.games()
    ladder.add(result(planned))
