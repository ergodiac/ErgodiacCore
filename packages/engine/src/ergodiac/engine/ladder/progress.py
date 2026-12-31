"""Which game of a block comes next, worked out from the results so far (6.3 of the rules)."""

from collections.abc import Sequence

from ergodiac.engine.ladder.results import GameResult

__all__ = ["next_game"]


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
    # A late result from an older store cannot reopen a block ended by a failed start.
    if any(game.failed_starts for game in played):
        return None
    last = played[-1]
    if last.host_failed and sum(game.game == last.game for game in played) <= repeats:
        return last.game
    return last.game + 1 if last.game + 1 < players else None
