"""How a match ended."""

from typing import Annotated, Self

from pydantic import Field, JsonValue, model_validator

from ergodiac.core.models import InputModel, Seat

__all__ = ["Outcome"]


class Outcome(InputModel):
    """The result of a match, as the game reports it.

    Lists have one entry for each player, in seat order. The game decides how a forfeit is punished,
    so a player who forfeited still has a score, and a rank if the game gives ranks.

    Attributes:
        scores: Each player's score. The game says whether higher or lower is better.
        ranks: Each player's rank, where 1 is best and equal players share a rank. Leave it out if
            ranks mean nothing in this game.
        reason: Why the match ended, such as `turn_limit`.
        forfeits: The players who forfeited, in increasing order.
        detail: Anything else the game reports.
    """

    scores: Annotated[tuple[float, ...], Field(min_length=1)]
    ranks: tuple[Annotated[int, Field(ge=1)], ...] | None = None
    reason: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
    forfeits: tuple[Seat, ...] = ()
    detail: dict[str, JsonValue] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check_players(self) -> Self:
        players = len(self.scores)
        if self.ranks is not None and (len(self.ranks) != players or max(self.ranks) > players):
            message = "ranks needs one entry for each score, from 1 to the number of players"
            raise ValueError(message)
        if list(self.forfeits) != sorted({seat for seat in self.forfeits if seat < players}):
            message = "forfeits lists different players, in increasing order"
            raise ValueError(message)
        return self
