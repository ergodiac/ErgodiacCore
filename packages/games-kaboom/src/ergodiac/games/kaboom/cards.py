"""The cards: how they are written, what they are worth, and which of them match."""

from typing import Final

__all__ = ["EFFECTS", "JOKER", "PACK_SIZE", "new_deck", "rank", "value"]

JOKER: Final = "Jo"
PACK_SIZE: Final = 54
RANKS: Final = ("A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K")
SUITS: Final = "scdh"
EFFECTS: Final = {"6": "six", "7": "seven", "J": "jack", "Q": "queen"}
_BLACK: Final = "sc"
_RED_KING: Final = 13


def new_deck(packs: int) -> list[str]:
    """Return the cards of some packs, not shuffled."""
    pack = [rank_ + suit for rank_ in RANKS for suit in SUITS] + [JOKER, JOKER]
    return pack * packs


def rank(card: str) -> str:
    """Return the rank of a card. Two cards match if their ranks are equal."""
    return card if card == JOKER else card[:-1]


def value(card: str) -> int:
    """Return what a card adds to the score of the hand that holds it."""
    if card == JOKER:
        return -1
    if rank(card) == "K":
        return 0 if card[-1] in _BLACK else _RED_KING
    return RANKS.index(rank(card)) + 1
