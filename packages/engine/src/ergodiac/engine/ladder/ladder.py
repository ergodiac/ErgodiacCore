"""Leads a ladder from game to game. Somebody else plays the games."""

from dataclasses import dataclass
from typing import Final, final

from ergodiac.engine.ladder.progress import next_game
from ergodiac.engine.ladder.rating import Line, leaderboard
from ergodiac.engine.ladder.results import GameResult, LadderRules
from ergodiac.engine.ladder.rounds import block_seats, plan_round, should_pause
from ergodiac.engine.ladder.store import LadderStore

__all__ = ["Ladder", "NextGame"]


@final
@dataclass(frozen=True, slots=True)
class NextGame:
    """The game that must be played next.

    Attributes:
        round: The number of the round, from 1.
        block: The number of the block, from 1.
        game: The number of the game in its block, from 0.
        seats: The names of the entries, in seat order.
    """

    round: int
    block: int
    game: int
    seats: tuple[str, ...]


@final
class Ladder:
    """A ladder whose memory is a file, so it goes on where it was after any interruption."""

    def __init__(self, store: LadderStore, rules: LadderRules) -> None:
        """Lead the ladder of a file.

        Args:
            store: The file.
            rules: The settings. They may change between two games.
        """
        self.store: Final = store
        self.rules: Final = rules

    def open_game(self) -> NextGame | None:
        """Return the next game of the last round, or None if the round is over."""
        number = self.store.last_round()
        gone = {entry.name for entry in self.store.entries() if entry.gone}
        for block, table in self.store.blocks(number).items():
            if gone.intersection(table):
                continue
            played = self.store.games(block)
            game = next_game(played, len(table), self.rules.repeats)
            if game is not None:
                return NextGame(number, block, game, block_seats(table, game))
        return None

    def next(self) -> NextGame | None:
        """Return the game that must be played next. After the end of a round, plan another one.

        Returns:
            The game, or None if there are too few entries for a round.
        """
        game = self.open_game()
        if game is not None:
            return game
        played = {line.entry.name: line.games for line in self.leaderboard()}
        number = self.store.last_round() + 1
        store = self.store
        tables = plan_round(store.entries(), played, store.players, store.seed, number)
        if not tables:
            return None
        store.plan(number, tables)
        return self.open_game()

    def add(self, game: GameResult) -> tuple[str, ...]:
        """Keep the result of a game, and pause the bots that often do not start.

        Args:
            game: The game.

        Returns:
            The names of the entries that are paused because of it.
        """
        self.store.add(game)
        failed = {game.players[seat].entry for seat in game.failed_starts}
        paused: list[str] = []
        most = max(self.rules.failed_in_a_row, self.rules.failed_of)
        for entry in self.store.entries():
            if entry.name not in failed or entry.paused:
                continue
            if should_pause(self.store.recent_starts(entry, most), self.rules):
                self.store.put_entry(entry.model_copy(update={"paused": True}))
                paused.append(entry.name)
        return tuple(paused)

    def resume(self, name: str) -> None:
        """Let a paused entry play again.

        Args:
            name: The name of the entry.

        Raises:
            KeyError: If there is no such entry.
        """
        entry = {entry.name: entry for entry in self.store.entries()}[name]
        self.store.put_entry(entry.model_copy(update={"paused": False}), fresh=True)

    def leaderboard(self) -> tuple[Line, ...]:
        """Compute the leaderboard from all the results that count."""
        return leaderboard(self.store.entries(), self.store.counted(), self.rules)
