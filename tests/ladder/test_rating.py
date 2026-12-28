"""Sections 3 to 5 of `specs/ladder/README.md`. The expected numbers were worked out by hand."""

import math
from collections.abc import Sequence
from fractions import Fraction

import pytest
from hypothesis import given
from hypothesis import strategies as st
from made import entry, game

from ergodiac.engine.ladder import LadderRules, Rating, leaderboard, points
from ergodiac.engine.ladder.rating import rate

RULES = LadderRules()


# Points.


@pytest.mark.parametrize(
    ("ranks", "expected"),
    [
        ([1, 2, 3, 4], [3, 2, 1, 0]),
        ([4, 1, 3, 2], [0, 3, 1, 2]),
        ([1, 2, 2, 4], [3, 1.5, 1.5, 0]),
        ([1, 2, 3, 3], [3, 2, 0.5, 0.5]),
        ([1, 1, 1, 1], [1.5, 1.5, 1.5, 1.5]),
        ([1, 1, 1], [1, 1, 1]),
        ([2, 1], [0, 1]),
    ],
)
def test_the_points_of_a_place(ranks: list[int], expected: list[float]):
    assert list(points(game("abcd"[: len(ranks)], ranks)).values()) == expected


def test_without_ranks_the_scores_decide():
    scores = [5.0, -1.0, 5.0, 7.5]

    assert points(game("abcd", scores=scores)) == {0: 1.5, 1: 0, 2: 1.5, 3: 3}
    assert points(game("abcd", scores=scores, higher=False)) == {0: 1.5, 1: 3, 2: 1.5, 3: 0}


def test_a_player_who_forfeits_still_gets_what_the_game_says():
    assert points(game("ab", [2, 1], faults=[(0, "crash")])) == {0: 0, 1: 1}


def test_only_those_who_did_not_start_get_a_result_of_a_void_game():
    spoiled = game("abcd", faults=[(2, "timeout"), (0, "crash")])

    assert spoiled.failed_starts == (0, 2)
    assert points(spoiled) == {0: 0, 2: 0}


@pytest.mark.parametrize("code", ["game_error", "host_fault"])
def test_nobody_gets_a_result_if_no_bot_is_to_blame(code: str):
    assert points(game("abcd", faults=[(None, code)])) == {}


# Rating.


def test_the_example_of_the_rules():
    old = [
        game("abcd", [4 - gain, *rest], block=7, number=i, old="a")
        for i, (gain, rest) in enumerate(
            [(0, [1, 2, 3]), (1, [1, 2, 4]), (0, [1, 2, 3]), (1, [1, 2, 4])]
        )
    ]
    new = [
        game("abcd", [4 - gain, *rest], block=9, number=i)
        for i, (gain, rest) in enumerate(
            [(3, [2, 3, 4]), (2, [1, 3, 4]), (3, [2, 3, 4]), (1, [1, 2, 4])]
        )
    ]

    line = next(
        line
        for line in leaderboard([entry("a")], [*old, *new], LadderRules(old_games=2))
        if line.entry.name == "a"
    )

    assert line.rating.value == pytest.approx(10 / 6)
    assert line.rating.low == pytest.approx(0.1422, abs=5e-5)
    assert line.rating.high == 3
    assert (line.games, line.current) == (8, 4)


def test_old_games_weigh_the_same_until_there_are_too_many():
    # 41 old games with 1 point each, and 40 new ones without any.
    games = [game("ab", [1, 2], block=i, old="a") for i in range(1, 42)]
    games += [game("ab", [2, 1], block=i) for i in range(42, 82)]

    one = leaderboard([entry("a")], games, LadderRules(old_games=41))[0].rating.value
    two = leaderboard([entry("a")], games, LadderRules(old_games=40))[0].rating.value

    assert one == 41 / 81
    assert two == pytest.approx(1 / 2)


def test_going_back_to_an_earlier_version_makes_its_games_current():
    games = [game("ab", [1, 2], block=1, old="a"), game("ab", [2, 1], block=2)]

    assert leaderboard([entry("a", current=1)], games, RULES)[0].current == 1
    assert leaderboard([entry("a", current=0)], games, RULES)[0].current == 1


def test_one_block_says_nothing_about_luck():
    assert rate([[(1.0, 3.0), (1.0, 2.0)]], 3) == Rating(2.5, 0, 3)


weights = st.sampled_from([1.0, 0.5, 0.25])
gains = st.sampled_from([0.0, 0.5, 1.0, 1.5, 2.0, 3.0])
results = st.lists(
    st.lists(st.tuples(weights, gains), min_size=1, max_size=4), min_size=2, max_size=12
)


@given(results)
def test_the_rating_agrees_with_exact_arithmetic(blocks: Sequence[Sequence[tuple[float, float]]]):
    exact = [[(Fraction(w), Fraction(p)) for w, p in block] for block in blocks]
    everything = [result for block in exact for result in block]
    total = sum(w for w, _ in everything)
    value = sum(w * p for w, p in everything) / total
    squares = sum(sum(w * (p - value) for w, p in block) ** 2 for block in exact)
    error = math.sqrt(squares * len(exact) / (len(exact) - 1)) / total

    rating = rate(blocks, 3)

    assert rating.value == pytest.approx(float(value))
    assert rating.low == pytest.approx(max(0, value - 1.96 * error), abs=1e-7)
    assert rating.high == pytest.approx(min(3, value + 1.96 * error), abs=1e-7)


# The leaderboard.


def test_the_leaderboard():
    # Two blocks, in which a always wins, b and c share, and d always loses.
    games = [game("abcd", [1, 2, 2, 4], block=block) for block in (1, 2)]

    lines = leaderboard([entry(name) for name in "dcbax"], games, RULES)

    assert [(line.place, line.entry.name, line.rating.value) for line in lines] == [
        (1, "a", 3),
        (2, "b", 1.5),
        (2, "c", 1.5),
        (4, "d", 0),
    ]
    # Every block was the same, so no range is wider than a point.
    assert [(line.best, line.worst) for line in lines] == [(1, 1), (2, 3), (2, 3), (4, 4)]
    assert all(line.provisional for line in lines)


def test_ranges_that_overlap_leave_the_place_open():
    # a gets 1 1 0 and b 0 0 1, so luck may have decided. c only plays d, and always wins.
    games = [game("ab", ranks, block=i) for i, ranks in enumerate([[1, 2], [1, 2], [2, 1]], 1)]
    games += [game("cd", [1, 2], block=i) for i in range(4, 7)]

    lines = {line.entry.name: line for line in leaderboard(map(entry, "abcd"), games, RULES)}

    # The error of a is sqrt(3 / 2 * (1/9 + 1/9 + 4/9)) / 3 = 1 / 3.
    assert lines["a"].rating.low == pytest.approx(2 / 3 - 1.96 / 3)
    assert lines["a"].rating.high == 1
    assert lines["b"].rating.high == pytest.approx(1 / 3 + 1.96 / 3)
    assert {name: (x.place, x.best, x.worst) for name, x in lines.items()} == {
        "c": (1, 1, 2),
        "a": (2, 1, 3),
        "b": (3, 2, 4),
        "d": (4, 3, 4),
    }


def test_a_paused_entry_stays_and_one_that_left_does_not():
    games = [game("abc", [1, 2, 3])]
    entries = [entry("a", gone=True), entry("b", paused=True), entry("c")]

    lines = leaderboard(entries, games, RULES)

    assert [(line.place, line.entry.name, line.rating.value) for line in lines] == [
        (1, "b", 1),
        (2, "c", 0),
    ]


def test_a_place_is_provisional_until_there_are_enough_games():
    games = [game("ab", [1, 2], block=i) for i in range(1, 4)]

    assert leaderboard([entry("a")], games, LadderRules(provisional=4))[0].provisional
    assert not leaderboard([entry("a")], games, LadderRules(provisional=3))[0].provisional
