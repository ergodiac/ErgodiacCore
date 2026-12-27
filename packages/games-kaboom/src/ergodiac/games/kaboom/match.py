"""One match: its state, and the few steps that every part of the rules needs."""

from collections.abc import Generator, Mapping
from typing import Final, final

from ergodiac.core.env import Turn
from ergodiac.core.rng import Rng
from ergodiac.games.kaboom.cards import new_deck, value
from ergodiac.games.kaboom.config import KaboomConfig
from ergodiac.games.kaboom.journal import Journal
from ergodiac.games.kaboom.table import Place, Table

__all__ = ["Asking", "Match", "Part", "Placed", "ref"]

type Asking = Generator[dict[int, str], Turn, Turn]
"""It yields the phase of each player who must act, and gets what became of these requests."""

type Part = Generator[dict[int, str], Turn]
"""A part of the rules. It asks the players with `yield`, as often as it needs."""

type Placed = tuple[int, str]
"""A card on the pile whose effect is still to come, and the player who may use it."""


def ref(place: Place) -> dict[str, int]:
    """Write a place as the players see it."""
    return {"seat": place[0], "pos": place[1]}


@final
class Match:
    """The state of one match."""

    def __init__(self, config: KaboomConfig, players: int, rng: Rng) -> None:
        """Shuffle the deck and deal the cards."""
        self.config: Final = config
        self.players: Final = players
        self.rng: Final = rng
        deck = new_deck(config.decks)
        rng.stream("deck").shuffle(deck)
        self.table: Final = Table(deck, players, config.hand_size, rng)
        self.journal: Final = Journal(config.log)
        for seat in range(players):
            for pos in range(config.dealt):
                self.table.put((seat, pos), deck.pop())
        # Before the first turn, the dealer counts as the active player.
        self.active: int = config.dealer
        self.caller: int | None = None
        # Who drew a card that is not played yet, and the card.
        self.drawn: tuple[int, str] | None = None
        self.turns: Final = [0] * players
        self.cap_reached: bool = False
        self.in_a_row: Final = [0] * players
        self.pair_faults: Final = [0] * players
        self.now: Mapping[int, Mapping[str, object]] = {}
        self.ending: str | None = None
        self.no_cards: bool = False
        # Who is out, with the value of the hand at that moment.
        self.out: Final[dict[int, int]] = {}
        # Whose hand must still be dealt out, with the moment when they went out.
        self.waiting: list[tuple[int, int]] = []
        self.dealing_out: bool = False
        self._moment: int = 0

    def live(self) -> list[int]:
        """Return the players who are still in."""
        return [seat for seat in range(self.players) if seat not in self.out]

    def after(self, seat: int) -> list[int]:
        """Return all seats, from the next one round the table to this one."""
        return [(seat + step) % self.players for step in range(1, self.players + 1)]

    def end(self, why: str) -> None:
        """End play. The first reason counts."""
        self.ending = self.ending or why

    def ask(
        self,
        asked: Mapping[int, str],
        now: Mapping[int, Mapping[str, object]] | None = None,
        *,
        same_round: bool = False,
    ) -> Asking:
        """Ask some players at the same time, and count their faults.

        Args:
            asked: The phase for each player.
            now: What each request is about.
            same_round: Whether this still belongs to the round of the last question.
        """
        self.now = now or {}
        self._moment += not same_round
        turn = yield dict(asked)
        for seat in asked:
            if seat in turn.actions:
                self.in_a_row[seat] = 0
                continue
            self.in_a_row[seat] += 1
            if seat in turn.forfeits:
                self.put_out(seat, "forfeit")
            elif self.in_a_row[seat] >= self.config.fault_limit:
                self.put_out(seat, "faults")
        return turn

    def put_out(self, seat: int, why: str) -> None:
        """Take a player out of the match. The hand is dealt out later."""
        self.out[seat] = sum(value(card) for card in self.table.cards(seat))
        self.waiting.append((self._moment, seat))
        self.journal.say("out", seat=seat, why=why)

    def draw(self) -> str | None:
        """Take the top card of the deck. If there is none, play ends."""
        if not self.table.deck:
            if len(self.table.pile) <= 1:
                self.no_cards = True
                self.end("no_cards")
                return None
            self.journal.say("recycled", cards=self.table.recycle(self.config.pile_history))
        return self.table.deck.pop()

    def place(self, seat: int, card: str, why: str, place: Place | None = None) -> None:
        """Lay a card on the pile."""
        self.table.pile.append(card)
        came_from = None if place is None else ref(place)
        self.journal.say("placed", seat=seat, card=card, why=why, place=came_from)

    def look(self, seat: int, place: Place, why: str) -> str:
        """Let a player look at a card. The others see only where."""
        self.journal.say("looked", seat=seat, place=ref(place), why=why)
        card = self.table.learn([seat], place, "looked", self.journal.clock)
        self.journal.tell(seat, "seen", place=ref(place), card=card)
        return card

    def penalty(self, seat: int, why: str) -> None:
        """Deal a card that nobody sees. Without room for it, the player is out."""
        if seat in self.out:
            return
        empty = self.table.empty(seat)
        if not empty:
            self.put_out(seat, "hand_full")
            return
        card = self.draw()
        if card is not None:
            self.table.put((seat, empty[0]), card)
            self.journal.say("penalty", seat=seat, pos=empty[0], why=why)
