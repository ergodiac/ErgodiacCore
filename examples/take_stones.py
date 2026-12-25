"""Take stones: two players take turns, and whoever takes the last stone wins."""

from pydantic import Field

from ergodiac.core.env import (
    Environment,
    InputModel,
    LegalAction,
    Outcome,
    Properties,
    Turn,
    allow,
    integer,
)


class TakeStonesConfig(InputModel):
    """The settings that an organiser can change."""

    stones: int = Field(default=15, ge=1, le=1000, description="Stones on the table at the start.")
    most: int = Field(default=3, ge=1, le=100, description="The most that a player may take.")


class TakeStones(Environment[TakeStonesConfig]):
    """One match."""

    properties = Properties(name="take_stones", rules_version=1, min_players=2, max_players=2)

    def setup(self) -> None:
        self.stones = self.config.stones
        self.turn = self.rng.stream("first_player").randint(0, 1)
        self.winner: int | None = None
        self.reason = "unfinished"

    def to_act(self) -> dict[int, str]:
        return {self.turn: "take"}

    def observe(self, seat: int) -> dict[str, object]:
        return {"stones": self.stones}

    def legal(self, seat: int) -> list[LegalAction]:
        return [allow("take", count=integer(1, min(self.config.most, self.stones)))]

    def apply(self, turn: Turn) -> None:
        if turn.forfeits:
            self.winner, self.reason = 1 - self.turn, "forfeit"
            return
        count = turn.actions[self.turn]["count"]
        self.stones -= count
        self.emit("taken", {"player": self.turn, "count": count})
        if self.stones == 0:
            self.winner, self.reason = self.turn, "last_stone"
        self.turn = 1 - self.turn

    def is_over(self) -> bool:
        return self.winner is not None

    def outcome(self) -> Outcome:
        if self.winner is None:
            return Outcome(scores=(0.5, 0.5), reason=self.reason)
        return Outcome(scores=(1 - self.winner, self.winner), reason=self.reason)

    def state(self) -> dict[str, object]:
        return {"stones": self.stones, "turn": self.turn}
