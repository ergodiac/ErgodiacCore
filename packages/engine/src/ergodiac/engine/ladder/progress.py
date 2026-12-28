"""Which game of a block comes next, worked out from the results so far (6.3 of the rules)."""

from collections.abc import Sequence
from typing import Literal

from ergodiac.engine.ladder.results import GameResult

__all__ = ["next_game"]

type _Ending = Literal["done", "failed_start", "host_fault"]


def _ending(game: GameResult) -> _Ending:
    if game.failed_starts:
        return "failed_start"
    if game.result.status == "completed" or not game.host_failed:
        return "done"
    return "host_fault"


def next_game(played: Sequence[GameResult], players: int, repeats: int) -> int | None:
    """Return the number of the next game in a block.

    Args:
        played: The games of this block so far, in the order of play.
        players: The number of players, which is also the number of games.
        repeats: How often a game is played again after a fault of the computer.

    Returns:
        The number, from 0, or None if the block is over.
    """
    if not played:
        return 0
    last = played[-1]
    match _ending(last):
        case "failed_start":
            return None
        case "host_fault" if sum(game.game == last.game for game in played) <= repeats:
            return last.game
        case _:
            return last.game + 1 if last.game + 1 < players else None
