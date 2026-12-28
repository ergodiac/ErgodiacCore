"""Sections 6 and 7 of `specs/ladder/README.md`."""

from collections import Counter
from random import Random

import pytest
from hypothesis import given
from hypothesis import strategies as st
from made import entry

from ergodiac.core.seeds import MasterSeed
from ergodiac.engine.ladder import Entry, LadderRules, block_seats, plan_round, should_pause

SEED = MasterSeed("5e" * 32)


def field(count: int) -> list[Entry]:
    return [entry(f"bot {number:02}") for number in range(count)]


authors = st.lists(st.sampled_from("ABCDEFGHIJ"), max_size=24)


@given(authors, st.integers(2, 5), st.integers(1, 1000), st.randoms(use_true_random=False))
def test_a_round_is_fair(who: list[str], players: int, number: int, rng: Random):
    entries = [entry(f"bot {i:02}", author) for i, author in enumerate(who)]
    played = {one.name: rng.randint(0, 3) for one in entries}

    tables = plan_round(entries, played, players, SEED, number)

    author_of = {one.name: one.author for one in entries}
    seated = [name for table in tables for name in table]
    assert len(set(seated)) == len(seated)
    assert all(len(table) == players for table in tables)
    assert all(len({author_of[name] for name in table}) == players for table in tables)
    # There is no room for another table: with one more, some author would meet themselves.
    most = Counter(who)
    more = len(tables) + 1
    assert sum(min(count, more) for count in most.values()) < more * players
    # Whoever sits out has played as much, or the author has a seat at each table.
    busy = Counter(author_of[name] for name in seated)
    out = [one for one in entries if one.name not in seated and busy[one.author] < len(tables)]
    if seated and out:
        assert min(played[one.name] for one in out) >= max(played[name] for name in seated)


def test_no_round_without_enough_players():
    assert plan_round(field(3), {}, 4, SEED, 1) == ()
    assert plan_round([entry("a", "x"), entry("b", "x")], {}, 2, SEED, 1) == ()


def test_paused_entries_and_those_that_left_do_not_play():
    entries = [*field(4), entry("paused", paused=True), entry("gone", gone=True)]

    for number in range(1, 20):
        ((*table,),) = plan_round(entries, {}, 4, SEED, number)
        assert sorted(table) == [one.name for one in field(4)]


def test_an_author_with_many_entries_gets_one_seat_at_each_table():
    entries = [entry(f"mine {i}", "me") for i in range(9)] + field(6)

    tables = plan_round(entries, {}, 4, SEED, 1)

    # Three tables would need 12 players, and there are only 6 + 3.
    assert len(tables) == 2
    assert all(sum(name.startswith("mine") for name in table) == 1 for table in tables)


def test_the_order_of_the_entries_does_not_matter():
    entries = field(9)

    assert plan_round(entries, {}, 4, SEED, 3) == plan_round(entries[::-1], {}, 4, SEED, 3)


def test_everybody_meets_everybody_about_equally_often():
    rounds = 3000
    pairs: Counter[tuple[str, str]] = Counter()
    first: Counter[str] = Counter()
    for number in range(1, rounds + 1):
        for table in plan_round(field(8), {}, 4, SEED, number):
            first[table[0]] += 1
            pairs.update((a, b) for a in table for b in table if a < b)

    # Each pair meets with the chance 3 / 7, and each player starts at seat 0 with 1 / 4.
    assert len(pairs) == 28
    assert all(abs(count / rounds - 3 / 7) < 0.05 for count in pairs.values())
    assert all(abs(count / rounds - 1 / 4) < 0.05 for count in first.values())


def test_everybody_has_every_seat_once_in_a_block():
    seats = [block_seats("abcd", game) for game in range(4)]

    assert seats == [tuple("abcd"), tuple("dabc"), tuple("cdab"), tuple("bcda")]


@pytest.mark.parametrize(
    ("starts", "paused"),
    [
        ("", False),
        ("..xx", False),
        (".xxx", True),
        ("xxx.", False),
        ("x..x..x..x", False),
        ("x..x..x..x..x", True),
        # Only the last twenty count.
        ("x..x..x..x" + 10 * "." + "x", False),
        ("x" + 3 * "...x" + 6 * "." + "x", True),
    ],
)
def test_a_bot_that_often_does_not_start_is_paused(starts: str, paused: bool):  # noqa: FBT001  # reason: a parameter of the test
    assert should_pause([start == "x" for start in starts], LadderRules()) is paused
