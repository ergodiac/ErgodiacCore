"""Kuhn poker: the smallest poker game that rewards bluffing.

There are three cards: J, Q and K. Each player puts in 1 chip and gets one card, and nobody sees the
third. The first player checks or bets 1 chip.

- After a check, the second player checks, which leads to a showdown, or bets 1 chip.
- After a bet, the other player folds, or calls by putting in 1 chip, which leads to a showdown.

The higher card wins a showdown. A match is several hands, and the players swap who goes first. The
score is the chips won, which is negative for the player who lost them.

After a fold both cards stay secret, unless `show_after_fold` is set. A player who forfeits loses 2
chips, the most that a hand can cost, for the current hand and for every hand that is left.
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
)

CARDS = ("J", "Q", "K")  # from the lowest to the highest


class KuhnPokerConfig(InputModel):
    """The settings that an organiser can change."""

    hands: int = Field(default=20, ge=1, le=1000, description="The number of hands.")
    show_after_fold: bool = Field(default=False, description="Show both cards after a fold.")


class KuhnPoker(Environment[KuhnPokerConfig]):
    """One match."""

    properties = Properties(name="kuhn_poker", rules_version=1, min_players=2, max_players=2)

    def setup(self) -> None:
        self.chips = [0, 0]
        self.hands_played = 0
        self.last_hand: dict[str, object] | None = None
        self.forfeits: frozenset[int] = frozenset()
        self.first = self.rng.stream("first_player").randint(0, 1)
        self.deal()

    def deal(self) -> None:
        """Start a hand: one card each, and the third stays unseen."""
        deck: list[str] = list(CARDS)
        self.rng.stream("deck").shuffle(deck)
        self.cards, self.unseen = deck[:2], deck[2]
        self.moves: list[str] = []
        self.turn = self.first

    def to_act(self) -> dict[int, str]:
        return {self.turn: "answer_bet" if "bet" in self.moves else "check_or_bet"}

    def observe(self, seat: int) -> dict[str, object]:
        return {
            "card": self.cards[seat],
            "first": self.first,
            "moves": self.moves,
            "chips": self.chips,
            "hands_left": self.config.hands - self.hands_played,
            "last_hand": self.last_hand,
        }

    def legal(self, seat: int) -> list[LegalAction]:
        # The first rule is the default action, for a bot that fails.
        if "bet" in self.moves:
            return [allow("fold"), allow("call")]
        return [allow("check"), allow("bet")]

    def apply(self, turn: Turn) -> None:
        if turn.forfeits:
            self.forfeits = turn.forfeits
            cost = 2 * (self.config.hands - self.hands_played)
            self.chips[self.turn] -= cost
            self.chips[1 - self.turn] += cost
            return
        move = turn.actions[self.turn]["kind"]
        self.moves.append(move)
        self.emit("moved", {"player": self.turn, "move": move})
        if move == "fold":
            self.finish_hand(winner=1 - self.turn, chips=1, show=self.config.show_after_fold)
        elif move == "call" or self.moves == ["check", "check"]:
            ranks = [CARDS.index(card) for card in self.cards]
            chips = 2 if move == "call" else 1
            self.finish_hand(winner=ranks.index(max(ranks)), chips=chips, show=True)
        else:
            self.turn = 1 - self.turn

    def finish_hand(self, *, winner: int, chips: int, show: bool) -> None:
        """Move the chips, say who won, and deal the next hand if there is one."""
        self.chips[winner] += chips
        self.chips[1 - winner] -= chips
        cards = self.cards if show else None
        self.last_hand = {"winner": winner, "chips": chips, "cards": cards}
        self.emit("hand_finished", self.last_hand)
        self.hands_played += 1
        if not self.is_over():
            self.first = 1 - self.first
            self.deal()

    def is_over(self) -> bool:
        return bool(self.forfeits) or self.hands_played == self.config.hands

    def outcome(self) -> Outcome:
        """Count the finished hands. A hand that was stopped part-way costs nobody anything."""
        if self.forfeits:
            reason = "forfeit"
        else:
            reason = "all_hands_played" if self.is_over() else "unfinished"
        return Outcome(scores=tuple(self.chips), reason=reason)

    def state(self) -> dict[str, object]:
        # `last_hand` shows the cards of a finished hand if they are public, so these stay hidden.
        return {
            "cards": [hidden(card, [seat]) for seat, card in enumerate(self.cards)],
            "unseen": hidden(self.unseen, []),
            "first": self.first,
            "moves": self.moves,
            "chips": self.chips,
            "hands_played": self.hands_played,
            "last_hand": self.last_hand,
        }
