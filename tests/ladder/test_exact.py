"""Rounding does not decide who is better."""

import pytest
from hypothesis import given
from hypothesis import strategies as st
from made import entry, game

from ergodiac.engine.ladder import LadderRules
from ergodiac.engine.ladder.rating import leaderboard


@given(old=st.integers(0, 60), new=st.integers(0, 30))
def test_a_bot_that_always_wins_has_the_most_points_and_is_first(old: int, new: int):
    if old + new == 0:
        return
    games = [
        game("abcd", [1, 2, 3, 4], block=1 + i // 4, number=i % 4, old="a" if i < old else "")
        for i in range(old + new)
    ]
    first = leaderboard(map(entry, "abcd"), games, LadderRules(old_games=7))[0]
    assert first.rating.value == 3.0
    assert first.rating.low <= first.rating.value <= first.rating.high
    assert (first.place, first.best) == (1, 1)
    assert first.worst >= 1


@pytest.mark.parametrize("old", [43, 44, 97, 500])
def test_bots_that_always_win_share_the_first_place(old: int):
    order = [1, 2, 3, 4]
    games = [game("abde", order, block=1 + i // 4, number=i % 4, old="a") for i in range(old)]
    games += [game("abde", order, block=1000 + i) for i in range(3)]
    games += [game("cbde", order, block=2000 + i) for i in range(5)]
    first, second, *_ = leaderboard(map(entry, "abcde"), games, LadderRules())
    assert (first.entry.name, second.entry.name) == ("a", "c")
    assert (first.place, second.place) == (1, 1)
