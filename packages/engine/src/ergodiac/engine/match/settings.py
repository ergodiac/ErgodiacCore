"""The settings of one match."""

from typing import Annotated, Literal

from pydantic import Field

from ergodiac.core.clock import Clock
from ergodiac.core.models import Hash, InputModel

__all__ = ["BotVersion", "MatchSettings"]

type _Name = Annotated[str, Field(min_length=1, max_length=200)]


class BotVersion(InputModel):
    """Which bot plays.

    Attributes:
        name: The bot's name, as the organiser gives it.
        version_hash: The hash of its files and its command. See `ergodiac.core.bots`.
    """

    name: _Name
    version_hash: Hash


class MatchSettings(InputModel):
    """What the match loop needs to know, besides the game.

    Attributes:
        match_id: The match's identifier.
        game_version: The version of the game's code.
        package_hash: A hash of the game's code, if the organiser has one.
        bots: The bots, in seat order.
        clock: The time limits.
        observation: `recent` sends the game's events to the bots, and `complete` sends none.
        failures: The counted failure that makes a player forfeit.
        missed_in_a_row: So many requests in a row without an answer in time are a forfeit.
        ranked: Whether the match counts for a ranking.
        parallel_matches: How many matches run at once on the machine, if the organiser knows.
    """

    match_id: _Name
    game_version: _Name
    package_hash: Hash | None = None
    bots: Annotated[tuple[BotVersion, ...], Field(min_length=1)]
    clock: Clock
    observation: Literal["recent", "complete"] = "recent"
    failures: Annotated[int, Field(ge=1)] = 3
    missed_in_a_row: Annotated[int, Field(ge=1)] = 10
    ranked: bool = False
    parallel_matches: Annotated[int, Field(ge=1)] | None = None
