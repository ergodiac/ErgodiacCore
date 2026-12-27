"""Section 10 of the rules: where the cards are, and who knows them."""

import pytest

from ergodiac.core.rng import Rng
from ergodiac.core.seeds import GameSeed
from ergodiac.games.kaboom.table import HandEntry, Known, Table

ME, YOU, THIRD = 0, 1, 2


@pytest.fixture
def table() -> Table:
    """Three hands of up to four cards. Everybody has looked at their first one, at time 1."""
    table = Table(["9s", "8s"], 3, 4, Rng(GameSeed("ab" * 32)))
    for seat, cards in enumerate((["As", "2s"], ["3s", "4s", "5s"], ["6s"])):
        for pos, card in enumerate(cards):
            table.put((seat, pos), card)
        table.learn([seat], (seat, 0), "looked", 1)
    return table


def test_a_card_that_leaves_a_hand_is_forgotten_there(table: Table):
    table.learn([YOU, THIRD], (ME, 0), "looked", 2)

    assert table.take((ME, 0)) == "As"
    assert all((ME, 0) not in known for known in table.known)
    assert table.held(ME) == [1]
    assert table.empty(ME) == [0, 2, 3]


def test_a_new_card_is_known_to_nobody(table: Table):
    table.put((ME, 2), "Ks")

    assert all((ME, 2) not in known for known in table.known)


def test_memories_move_with_both_cards(table: Table):
    table.learn([ME], (YOU, 1), "looked", 2)

    table.exchange((ME, 0), (YOU, 1))

    assert table.cards(ME) == ["4s", "2s"]
    assert table.known[ME] == {
        (YOU, 1): Known("As", 1, "looked"),
        (ME, 0): Known("4s", 2, "looked"),
    }
    assert table.known[YOU] == {(YOU, 0): Known("3s", 1, "looked")}


def test_a_card_can_move_to_an_empty_place(table: Table):
    table.exchange((ME, 0), (THIRD, 3))

    assert table.held(ME) == [1]
    assert table.cards(THIRD) == ["6s", "As"]
    assert table.known[ME] == {(THIRD, 3): Known("As", 1, "looked")}


def test_seeing_a_card_again_renews_the_time(table: Table):
    table.learn([ME], (ME, 0), "tried", 7)

    assert table.known[ME] == {(ME, 0): Known("As", 7, "tried")}


def test_a_shuffled_hand_becomes_an_entry_for_everybody(table: Table):
    table.learn([ME], (YOU, 2), "looked", 2)
    table.learn([ME], (YOU, 0), "looked", 3)

    table.shuffle(YOU, 8, limit=10)

    assert sorted(table.cards(YOU)) == ["3s", "4s", "5s"]
    assert table.held(YOU) == [0, 1, 2]
    assert not any(seat == YOU for known in table.known for seat, _ in known)
    assert table.old_hands[ME] == [HandEntry(YOU, ("3s", "5s"), 3, 8)]
    assert table.old_hands[YOU] == [HandEntry(YOU, ("3s",), 3, 8)]
    assert table.old_hands[THIRD] == [HandEntry(YOU, (), 3, 8)]


def test_a_shuffle_can_give_every_order():
    seen: set[tuple[str, ...]] = set()
    table = Table([], 1, 4, Rng(GameSeed("ab" * 32)))
    for pos, card in ((0, "As"), (2, "2s"), (3, "3s")):
        table.put((0, pos), card)
    for _ in range(200):
        table.shuffle(0, 1, limit=0)
        seen.add(tuple(table.cards(0)))
        assert table.held(0) == [0, 2, 3]

    assert len(seen) == 6


def test_the_oldest_entries_of_each_hand_go_first(table: Table):
    for now, seat in enumerate((ME, YOU, ME, ME)):
        table.shuffle(seat, now, limit=2)

    assert [(entry.seat, entry.at) for entry in table.old_hands[ME]] == [(YOU, 1), (ME, 2), (ME, 3)]


def test_no_entry_is_kept_with_a_limit_of_none(table: Table):
    table.shuffle(ME, 1, limit=0)
    table.pile.extend(["Ks", "Qs"])
    table.recycle(limit=0)

    assert table.old_hands[ME] == []
    assert table.old_piles == []


def test_the_pile_goes_back_without_its_top_card(table: Table):
    table.deck.clear()
    table.pile.extend(["Ks", "10s", "Qs", "2h"])

    assert table.recycle(limit=5) == 3
    assert table.pile == ["2h"]
    assert sorted(table.deck) == ["10s", "Ks", "Qs"]
    assert table.old_piles == [["10s", "2h", "Ks", "Qs"]]


def test_only_the_last_old_piles_are_kept(table: Table):
    for card in ("As", "2s", "3s"):
        table.pile.extend([card, "Jo"])
        table.recycle(limit=2)

    assert [pile[0] for pile in table.old_piles] == ["2s", "3s"]


def test_a_card_is_never_laid_on_another(table: Table):
    with pytest.raises(LookupError):
        table.put((ME, 0), "Ks")


def test_an_empty_place_has_no_card_to_take(table: Table):
    with pytest.raises(LookupError):
        table.take((ME, 3))
