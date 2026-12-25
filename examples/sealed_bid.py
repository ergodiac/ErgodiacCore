"""Sealed bid: two players bid in secret for the value of each other's card.

Each round, both players get a secret card. Both bid at the same time, and both pay what they bid.
The higher bidder wins points equal to the opponent's card. Equal bids win nothing. Then the cards
and the bids are revealed, and the next round begins.

Points start at 0 and may become negative. A player who forfeits ends the match. They get the lowest
score that the settings allow: the highest bid paid in every round, and nothing won.
"""

from pydantic import Field

from ergodiac.core.env import (
    Environment,
    InputModel,
    LegalAction,
    Outcome,
    Properties,
    Turn,
    allow,
    hidden,
    integer,
)


class SealedBidConfig(InputModel):
    """The settings that an organiser can change."""

    rounds: int = Field(default=10, ge=1, le=1000, description="The number of rounds.")
    highest_card: int = Field(default=10, ge=1, le=1000, description="Cards go from 1 to this.")
    highest_bid: int = Field(default=5, ge=1, le=1000, description="Bids go from 0 to this.")


class SealedBid(Environment[SealedBidConfig]):
    """One match."""

    properties = Properties(name="sealed_bid", rules_version=1, min_players=2, max_players=2)

    def setup(self) -> None:
        self.points = [0, 0]
        self.rounds_played = 0
        self.last_round: dict[str, object] | None = None
        self.forfeits: frozenset[int] = frozenset()
        self.deal()

    def deal(self) -> None:
        """Give each player a new card. Both may get the same one."""
        cards = self.rng.stream("cards")
        self.cards = [cards.randint(1, self.config.highest_card) for _ in range(2)]

    def to_act(self) -> dict[int, str]:
        return {0: "bid", 1: "bid"}

    def observe(self, seat: int) -> dict[str, object]:
        return {
            "card": self.cards[seat],
            "points": self.points,
            "rounds_left": self.config.rounds - self.rounds_played,
            "highest_card": self.config.highest_card,
            "last_round": self.last_round,
        }

    def legal(self, seat: int) -> list[LegalAction]:
        return [allow("bid", points=integer(0, self.config.highest_bid))]

    def apply(self, turn: Turn) -> None:
        if turn.forfeits:
            self.forfeits = turn.forfeits
            return
        bids = [turn.actions[seat]["points"] for seat in range(2)]
        winner = None if bids[0] == bids[1] else bids.index(max(bids))
        for seat in range(2):
            self.points[seat] -= bids[seat]
        if winner is not None:
            self.points[winner] += self.cards[1 - winner]
        self.last_round = {"cards": self.cards, "bids": bids, "winner": winner}
        self.emit("revealed", self.last_round)
        self.rounds_played += 1
        if not self.is_over():
            self.deal()

    def is_over(self) -> bool:
        return bool(self.forfeits) or self.rounds_played == self.config.rounds

    def outcome(self) -> Outcome:
        lowest = -self.config.highest_bid * self.config.rounds
        scores = [lowest if seat in self.forfeits else self.points[seat] for seat in range(2)]
        if self.forfeits:
            reason = "forfeit"
        else:
            reason = "all_rounds_played" if self.is_over() else "unfinished"
        return Outcome(scores=tuple(scores), reason=reason)

    def state(self) -> dict[str, object]:
        # The cards of the last round were revealed, so they are no longer hidden.
        revealed = self.rounds_played == self.config.rounds
        return {
            "cards": [
                card if revealed else hidden(card, [seat]) for seat, card in enumerate(self.cards)
            ],
            "points": self.points,
            "rounds_played": self.rounds_played,
            "last_round": self.last_round,
        }
