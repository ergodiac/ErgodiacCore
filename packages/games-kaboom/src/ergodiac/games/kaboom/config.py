"""The settings of a match."""

from collections.abc import Mapping
from typing import Annotated, Self, cast

from pydantic import Field, model_validator

from ergodiac.core.env import InputModel
from ergodiac.games.kaboom.cards import PACK_SIZE

__all__ = ["LONGEST_QUEUE", "KaboomConfig"]

LONGEST_QUEUE = 1000  # The most items that the library allows in a list.
_MOST_DECKS = 4
_MOST_POSITIONS = 200
# With more, a request could be longer than the library allows.
_MOST_ENTRIES = 20
_MOST_EVENTS = 800


class KaboomConfig(InputModel):
    """The settings that an organiser can change. Section 13 of the rules explains them.

    A default that depends on the number of decks, or on the cards dealt, is worked out when the
    setting is left out.
    """

    decks: Annotated[int, Field(ge=1, le=_MOST_DECKS, description="Packs of 54 cards.")] = 1
    dealt: Annotated[int, Field(ge=1, description="Cards for each player at the start.")] = 6
    hand_size: Annotated[
        int,
        Field(ge=1, le=_MOST_POSITIONS, description="Positions in a hand. 4 for each card dealt."),
    ] = 24
    dealer: Annotated[int, Field(ge=0, description="The seat before the first player.")] = 0
    turn_cap: Annotated[
        int, Field(ge=1, description="Turns for each player before play is stopped.")
    ] = 150
    turns_before_call: Annotated[
        int, Field(ge=0, description="Turns that everybody has before a call. 5 for each deck.")
    ] = 5
    pair_rounds: Annotated[int, Field(ge=1, description="The most rounds of pair-making.")] = 10
    queue: Annotated[
        int,
        Field(ge=1, le=LONGEST_QUEUE, description="The most entries in a queue. 8 for each deck."),
    ] = 8
    fault_limit: Annotated[
        int, Field(ge=1, description="A player is out after so many faults in a row.")
    ] = 12
    faults_per_card: Annotated[
        int, Field(ge=1, description="So many faults in pair-making cost one penalty card.")
    ] = 3
    hand_history: Annotated[
        int, Field(ge=0, le=_MOST_ENTRIES, description="Entries kept for each hand.")
    ] = 10
    pile_history: Annotated[
        int, Field(ge=0, le=_MOST_ENTRIES, description="Old piles that are kept.")
    ] = 5
    log: Annotated[
        int, Field(ge=1, le=_MOST_EVENTS, description="Public events that each request holds.")
    ] = 200

    @model_validator(mode="before")
    @classmethod
    def _defaults(cls, given: object) -> object:
        """Work out the defaults that depend on other settings."""
        if not isinstance(given, Mapping):
            return given
        settings = cast("Mapping[str, object]", given)
        decks, dealt = settings.get("decks", 1), settings.get("dealt", 6)
        worked_out: dict[str, object] = {}
        # A wrong value is left alone here, so that pydantic can say what is wrong with it.
        if type(decks) is int:
            worked_out |= {
                "turn_cap": 75 + 75 * decks,
                "turns_before_call": 5 * decks,
                "queue": 8 * decks,
                "fault_limit": 12 * decks,
                "log": 200 * decks,
            }
        if type(dealt) is int:
            worked_out["hand_size"] = min(4 * dealt, _MOST_POSITIONS)
        return worked_out | dict(settings)

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.hand_size < self.dealt:
            message = f"hand_size is {self.hand_size}, but {self.dealt} cards are dealt"
            raise ValueError(message)
        return self

    def problem(self, players: int) -> str | None:
        """Say why this number of players cannot play with these settings, or None."""
        if self.dealer >= players:
            return f"dealer is {self.dealer}, but the last seat is {players - 1}"
        if self.dealt * players >= self.decks * PACK_SIZE:
            return f"{players} players with {self.dealt} cards each leave no card in the deck"
        return None

    def warnings(self) -> list[str]:
        """Name the settings that work, but are outside the usual range."""
        found: list[str] = []
        low, high = 2 * self.dealt, PACK_SIZE * self.decks // 2
        if not low <= self.hand_size <= high:
            found.append(f"hand_size is {self.hand_size}, and usually from {low} to {high}")
        if self.turn_cap <= self.turns_before_call:
            found.append("turn_cap is not more than turns_before_call, so hardly anybody can call")
        return found
