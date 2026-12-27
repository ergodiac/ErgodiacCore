"""The table: where every card is, and what each player knows about it.

Every method that moves a card also moves what the players know, so the two cannot disagree. The
rules are section 10 and section 15 of `specs/games/kaboom.md`.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final, final

from ergodiac.core.rng import Rng

__all__ = ["HandEntry", "Known", "Place", "Table"]

type Place = tuple[int, int]
"""A seat and a position."""


@final
@dataclass(frozen=True, slots=True)
class Known:
    """A card that a player knows: which, since which public event, and from what."""

    card: str
    since: int
    how: str


@final
@dataclass(frozen=True, slots=True)
class HandEntry:
    """What a player knew about a hand before it was shuffled."""

    seat: int
    cards: tuple[str, ...]
    size: int
    at: int


@final
class Table:
    """The deck, the pile and the hands, with each player's memory of them."""

    def __init__(self, deck: list[str], players: int, hand_size: int, rng: Rng) -> None:
        """Put a deck on the table. It must be shuffled already. Its last card is the top one."""
        self.deck: Final = deck
        self.pile: Final[list[str]] = []
        self.hands: Final[list[list[str | None]]] = [[None] * hand_size for _ in range(players)]
        self.known: Final[list[dict[Place, Known]]] = [{} for _ in range(players)]
        self.old_hands: Final[list[list[HandEntry]]] = [[] for _ in range(players)]
        self.old_piles: Final[list[list[str]]] = []
        self._rng: Final = rng

    # Looking, for the game itself.

    def held(self, seat: int) -> list[int]:
        """Return the positions of a hand that hold a card."""
        return [pos for pos, card in enumerate(self.hands[seat]) if card is not None]

    def empty(self, seat: int) -> list[int]:
        """Return the positions of a hand that are empty."""
        return [pos for pos, card in enumerate(self.hands[seat]) if card is None]

    def at(self, place: Place) -> str | None:
        """Return the card at a place, or None."""
        return self.hands[place[0]][place[1]]

    def card(self, place: Place) -> str:
        """Return the card at a place that is known to hold one."""
        card = self.at(place)
        if card is None:
            message = f"there is no card at {place}"
            raise LookupError(message)
        return card

    def cards(self, seat: int) -> list[str]:
        """Return the cards of a hand."""
        return [card for card in self.hands[seat] if card is not None]

    # What the players know.

    def who_knows(self, place: Place) -> list[int]:
        """Return the players who know the card at a place."""
        return [seat for seat, known in enumerate(self.known) if place in known]

    def learn(self, seats: Iterable[int], place: Place, how: str, now: int) -> str:
        """Let some players see the card at a place, and return it."""
        card = self.card(place)
        for seat in seats:
            self.known[seat][place] = Known(card, now, how)
        return card

    def _forget(self, place: Place) -> None:
        for known in self.known:
            _ = known.pop(place, None)

    # Moving cards.

    def take(self, place: Place) -> str:
        """Take a card out of a hand. Nobody knows a card at this place any more."""
        card = self.card(place)
        self.hands[place[0]][place[1]] = None
        self._forget(place)
        return card

    def put(self, place: Place, card: str) -> None:
        """Lay a card at an empty place. Nobody knows it yet."""
        if self.at(place) is not None:
            message = f"there is a card at {place} already"
            raise LookupError(message)
        self.hands[place[0]][place[1]] = card

    def exchange(self, one: Place, other: Place) -> None:
        """Exchange what is at two places. Whoever knew a card knows it in its new place."""
        first, second = self.at(one), self.at(other)
        self.hands[one[0]][one[1]], self.hands[other[0]][other[1]] = second, first
        for known in self.known:
            was, will = known.pop(one, None), known.pop(other, None)
            if was:
                known[other] = was
            if will:
                known[one] = will

    def shuffle(self, seat: int, now: int, limit: int) -> None:
        """Shuffle a hand among the positions that hold a card.

        Args:
            seat: Whose hand.
            now: The number of the last public event.
            limit: How many entries each player keeps for each hand.
        """
        held = self.held(seat)
        for known, entries in zip(self.known, self.old_hands, strict=True):
            seen = [known.pop((seat, pos)).card for pos in held if (seat, pos) in known]
            entries.append(HandEntry(seat, tuple(sorted(seen)), len(held), now))
            of_this_hand = [entry for entry in entries if entry.seat == seat]
            for entry in of_this_hand[: max(0, len(of_this_hand) - limit)]:
                entries.remove(entry)
        cards = self.cards(seat)
        self._rng.stream("shuffle").shuffle(cards)
        for pos, card in zip(held, cards, strict=True):
            self.hands[seat][pos] = card

    def recycle(self, limit: int) -> int:
        """Make the pile, except its top card, the new deck.

        Args:
            limit: How many old piles are remembered.

        Returns:
            The number of cards that went back.
        """
        self.old_piles.append(sorted(self.pile))
        del self.old_piles[: max(0, len(self.old_piles) - limit)]
        self.deck.extend(self.pile[:-1])
        del self.pile[:-1]
        self._rng.stream("recycle").shuffle(self.deck)
        return len(self.deck)
