"""Section 1 of the rules: the cards."""

from collections import Counter

import pytest

from ergodiac.games.kaboom.cards import new_deck, rank, value


def test_a_pack_has_four_of_each_rank_and_two_jokers():
    deck = new_deck(1)

    assert len(deck) == len(set(deck)) + 1 == 54
    assert deck.count("Jo") == 2
    assert set(Counter(map(rank, deck)).values()) == {4, 2}


def test_more_packs_have_all_cards_more_often():
    assert Counter(new_deck(3)) == {card: 3 * n for card, n in Counter(new_deck(1)).items()}


@pytest.mark.parametrize(
    ("card", "points"),
    [
        *[("As", 1), ("2h", 2), ("9c", 9), ("10d", 10), ("Js", 11), ("Qh", 12)],
        *[("Ks", 0), ("Kc", 0), ("Kh", 13), ("Kd", 13), ("Jo", -1)],
    ],
)
def test_the_value_of_a_card(card: str, points: int):
    assert value(card) == points


def test_a_pack_is_worth_the_same_in_total():
    assert sum(map(value, new_deck(1))) == 4 * sum(range(1, 13)) + 2 * 13 - 2


def test_cards_match_by_rank_alone():
    assert rank("Ks") == rank("Kd")
    assert rank("10h") == rank("10c") != rank("Ah")
    assert rank("Jo") != rank("Js")
