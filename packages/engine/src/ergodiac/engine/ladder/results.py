"""What a ladder keeps about its entries and games, and the points for one game."""

from collections import Counter
from typing import Annotated

from pydantic import Field

from ergodiac.core.models import Hash, InputModel, OutputModel
from ergodiac.core.replay import Header, Result

__all__ = ["Entry", "GameResult", "LadderRules", "Player", "points"]

type Name = Annotated[str, Field(min_length=1, max_length=200)]
type Count = Annotated[int, Field(ge=0)]
type AtLeastOne = Annotated[int, Field(ge=1)]


class LadderRules(InputModel):
    """The settings of section 2 of `specs/ladder/README.md`.

    Attributes:
        old_games: The old versions of an entry weigh at most as much as so many games.
        provisional: With fewer games, a place is provisional.
        failed_in_a_row: So many failed starts in a row pause a bot.
        failed: So many failed starts among the last `failed_of` games pause it as well.
        failed_of: See `failed`.
        repeats: How often a game is played again after a fault of the computer.
    """

    old_games: AtLeastOne = 40
    provisional: Count = 80
    failed_in_a_row: AtLeastOne = 3
    failed: AtLeastOne = 5
    failed_of: AtLeastOne = 20
    repeats: Count = 2


class Entry(InputModel):
    """One place on the leaderboard.

    Attributes:
        name: The name of the entry.
        author: Who sent it. Two entries of one author never meet.
        version: The hash of the current version.
        paused: Whether it sits out because it often did not start.
        gone: Whether it has left the ladder.
    """

    name: Name
    author: Name
    version: Hash
    paused: bool = False
    gone: bool = False


class Player(OutputModel):
    """Who sat in one seat.

    Attributes:
        entry: The name of the entry.
        version: The hash of the version that played.
    """

    entry: Name
    version: Hash


class GameResult(OutputModel):
    """One game of a ladder. It is kept as it came, so that it can be rated again in another way.

    Attributes:
        match_id: The match's identifier, which is also in its replay.
        round: The number of the round, from 1.
        block: The number of the block, from 1. It counts on from round to round.
        game: The number of the game in its block, from 0.
        players: Who played, in seat order.
        rules_version: The version of the game's rules.
        higher_score_wins: Whether a higher score is better in this game.
        result: How the match ended.
        header: How it was played: with which settings, time limits and protections. It is None
            if there is no replay, as after a fault of the computer.
    """

    match_id: Name
    round: AtLeastOne
    block: AtLeastOne
    game: Count
    players: Annotated[tuple[Player, ...], Field(min_length=2)]
    rules_version: AtLeastOne
    higher_score_wins: bool
    result: Result
    header: Header | None = None

    @property
    def failed_starts(self) -> tuple[int, ...]:
        """The seats whose bot did not start in a game with no host or game fault."""
        if self.result.status == "completed" or any(
            fault.code in {"host_fault", "game_error"} for fault in self.result.faults
        ):
            return ()
        return tuple(
            sorted({f.seat for f in self.result.faults if f.seat is not None and f.step is None})
        )

    @property
    def host_failed(self) -> bool:
        """Whether a failure of the computer voided the game."""
        return self.result.status != "completed" and any(
            fault.code == "host_fault" for fault in self.result.faults
        )


def points(game: GameResult) -> dict[int, float]:
    """Return the points for one game, for each seat that gets a result (section 3).

    Args:
        game: The game.

    Returns:
        The points by seat. It is empty if the game counts for nobody.
    """
    outcome = game.result.outcome
    if game.result.status != "completed" or outcome is None:
        # Older files can contain failed starts for seats that had no player.
        return dict.fromkeys(
            (seat for seat in game.failed_starts if 0 <= seat < len(game.players)), 0.0
        )
    ranks = outcome.ranks
    if ranks is None:
        sign = -1 if game.higher_score_wins else 1
        scores = [sign * score for score in outcome.scores]
        ranks = tuple(1 + sum(other < score for other in scores) for score in scores)
    sharing = Counter(ranks)
    return {seat: len(ranks) - rank - (sharing[rank] - 1) / 2 for seat, rank in enumerate(ranks)}
