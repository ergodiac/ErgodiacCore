"""Games that are struck out count for nobody, and this can be undone."""

from pathlib import Path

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


@pytest.fixture
def ladder(tmp_path: Path):
    with LadderStore(tmp_path / "ladder.sqlite", "kaboom", 2) as store:
        for name in "abcd":
            store.put_entry(entry(name))
        yield Ladder(store, LadderRules())


def play(ladder: Ladder, *, broken: str = "") -> NextGame:
    """Play the next game. The name that comes first in the alphabet wins."""
    planned = ladder.next()
    assert planned is not None
    order = sorted(planned.seats)
    if broken in planned.seats:
        fault = Fault(seat=planned.seats.index(broken), code="handshake_failed")
        ended = Result(status="void", outcome=None, faults=(fault,))
    else:
        ranks = tuple(order.index(name) + 1 for name in planned.seats)
        ended = Result(
            status="completed", outcome=Outcome(scores=(0, 0), ranks=ranks, reason="over")
        )
    _ = ladder.add(
        GameResult(
            match_id=f"{planned.block}-{planned.game}",
            round=planned.round,
            block=planned.block,
            game=planned.game,
            players=tuple(Player(entry=name, version=version(1)) for name in planned.seats),
            rules_version=1,
            higher_score_wins=True,
            result=ended,
        )
    )
    return planned


def games(ladder: Ladder) -> dict[str, int]:
    return {line.entry.name: line.games for line in ladder.leaderboard()}


def test_a_struck_game_counts_for_nobody_and_can_come_back(ladder: Ladder):
    first = play(ladder)
    _ = play(ladder)
    before = ladder.leaderboard()

    ladder.store.strike(["1-0"])
    ladder.store.strike(["1-0"])
    assert games(ladder) == dict.fromkeys(first.seats, 1)
    assert len(ladder.store.games()) == 2
    assert [game.match_id for game in ladder.store.counted()] == ["1-1"]

    ladder.store.strike(["1-0"], undo=True)
    assert ladder.leaderboard() == before


def test_the_block_goes_on(ladder: Ladder):
    _ = play(ladder)
    ladder.store.strike(["1-0"])
    following = play(ladder)
    assert (following.block, following.game) == (1, 1)


def test_those_who_lost_games_are_preferred_in_the_next_round(ladder: Ladder):
    ladder.store.put_entry(entry("e"))  # So one of the five sits out in each round.
    seen = [set(play(ladder).seats) for _ in range(4)]
    ladder.store.strike(["1-0", "1-1"])
    without_games = set("abcde") - seen[2]
    _ = ladder.next()
    second = {name for seats in ladder.store.blocks(2).values() for name in seats}
    assert without_games < second


def test_a_struck_failed_start_does_not_count_for_a_pause(ladder: Ladder):
    struck = 0
    for _ in range(12):
        planned = play(ladder, broken="a")
        if "a" in planned.seats:
            ladder.store.strike([f"{planned.block}-{planned.game}"])
            struck += 1
    assert struck > 3
    assert not any(one.paused for one in ladder.store.entries())


def test_an_unknown_match_changes_nothing(ladder: Ladder):
    _ = play(ladder)
    with pytest.raises(LadderError, match="there is no match '9-9'"):
        ladder.store.strike(["1-0", "9-9"])
    assert len(ladder.store.counted()) == 1
