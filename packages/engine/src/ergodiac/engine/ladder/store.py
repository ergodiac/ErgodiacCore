"""Everything that a ladder must remember, in one SQLite file.

A result is written in one step, after its game is over. So a ladder that is stopped at any moment,
even by a power cut, goes on where it was: a game either has its result, or is played again.
"""

import json
import sqlite3
from collections.abc import Generator, Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Final, Self, cast, final

from ergodiac.core.seeds import MasterSeed
from ergodiac.engine.ladder.results import Entry, GameResult, Player, points
from ergodiac.engine.ladder.rounds import block_seats

__all__ = ["LadderError", "LadderStore"]

_VERSION = 1
_TABLES = """
CREATE TABLE ladder (one INTEGER PRIMARY KEY CHECK (one = 1), version INTEGER NOT NULL,
    game TEXT NOT NULL, players INTEGER NOT NULL, seed TEXT NOT NULL) STRICT;
CREATE TABLE entries (name TEXT PRIMARY KEY, entry TEXT NOT NULL,
    -- Only games after this one count for a pause.
    fresh_after INTEGER NOT NULL) STRICT;
CREATE TABLE blocks (block INTEGER PRIMARY KEY, round INTEGER NOT NULL,
    seats TEXT NOT NULL) STRICT;
CREATE TABLE games (number INTEGER PRIMARY KEY, block INTEGER NOT NULL REFERENCES blocks,
    game INTEGER NOT NULL, attempt INTEGER NOT NULL, match_id TEXT NOT NULL UNIQUE,
    result TEXT NOT NULL, UNIQUE (block, game, attempt)) STRICT;
-- Games that count for nobody. They stay in the table of games, so that this can be undone.
CREATE TABLE struck (match_id TEXT PRIMARY KEY REFERENCES games (match_id)) STRICT;
CREATE VIEW counted AS SELECT * FROM games WHERE match_id NOT IN (SELECT match_id FROM struck);
"""


class LadderError(ValueError):
    """The file of a ladder cannot be used, or not in this way."""


@final
class LadderStore:
    """The file of one ladder.

    Attributes:
        game: The name of the game.
        players: The number of players at a table.
        seed: The ladder's own seed, which decides who meets whom.
    """

    def __init__(self, file: Path, game: str, players: int) -> None:
        """Open the file, or create it.

        Args:
            file: The file.
            game: The name of the game. A ladder has only one.
            players: The number of players at a table, which cannot change either.

        Raises:
            LadderError: If the file is not that of a ladder, or of another one.
        """
        self._db: Final = sqlite3.connect(file, isolation_level=None, timeout=10)
        try:
            _ = self._db.execute("PRAGMA foreign_keys = ON")
            _ = self._db.execute("PRAGMA synchronous = FULL")
            with self._change():
                if not self._one("SELECT count(*) FROM sqlite_schema"):
                    for table in _TABLES.split(";")[:-1]:
                        _ = self._db.execute(table)
                    _ = self._db.execute(
                        "INSERT INTO ladder VALUES (1, ?, ?, ?, ?)",
                        (_VERSION, game, players, MasterSeed.generate().hex),
                    )
            row = cast(
                "tuple[int, str, int, str]",
                self._db.execute("SELECT version, game, players, seed FROM ladder").fetchone(),
            )
        except sqlite3.DatabaseError as error:
            self._db.close()
            message = f"{file} is not the file of a ladder, or is damaged: {error}"
            raise LadderError(message) from error
        version, had_game, had_players, seed = row
        if (version, had_game, had_players) != (_VERSION, game, players):
            self._db.close()
            message = (
                f"{file} belongs to a ladder of {had_game} with {had_players} players at a table "
                f"(format {version}), and not of {game} with {players} (format {_VERSION})"
            )
            raise LadderError(message)
        self.game: Final = game
        self.players: Final = players
        self.seed: Final = MasterSeed(seed)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        """Close the file."""
        self._db.close()

    @contextmanager
    def _change(self) -> Generator[None]:
        """Do all of the block or nothing. No other program can write meanwhile."""
        _ = self._db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            _ = self._db.execute("ROLLBACK")
            raise
        _ = self._db.execute("COMMIT")

    def _one(self, query: str, *values: object) -> int:
        return cast("tuple[int]", self._db.execute(query, values).fetchone())[0]

    def _texts(self, query: str, *values: object) -> Iterator[str]:
        """Return the only column of each row."""
        for (text,) in cast("Iterator[tuple[str]]", self._db.execute(query, values)):
            yield text

    # Entries.

    def entries(self) -> tuple[Entry, ...]:
        """Return all entries, ordered by name."""
        rows = self._texts("SELECT entry FROM entries ORDER BY name")
        return tuple(map(Entry.model_validate_json, rows))

    def put_entry(self, entry: Entry, *, fresh: bool = False) -> None:
        """Add an entry, or change it.

        Args:
            entry: The entry. Its name says which one it replaces.
            fresh: Whether its failed starts so far are forgotten, as after a new version.
        """
        with self._change():
            last = self._one("SELECT coalesce(max(number), 0) FROM games")
            _ = self._db.execute(
                """INSERT INTO entries VALUES (?, ?, ?) ON CONFLICT (name) DO UPDATE SET
                entry = excluded.entry,
                fresh_after = iif(?, excluded.fresh_after, fresh_after)""",
                (entry.name, entry.model_dump_json(), last, fresh),
            )

    def recent_starts(self, entry: Entry, most: int) -> list[bool]:
        """Return for the last results of a version whether the bot did not start.

        Args:
            entry: The entry. Only its current version counts, and only since it was made fresh.
            most: The highest number of results.

        Returns:
            The oldest one first.
        """
        after = self._one("SELECT fresh_after FROM entries WHERE name = ?", entry.name)
        found: list[bool] = []
        for text in self._texts(
            "SELECT result FROM counted WHERE number > ? ORDER BY number DESC", after
        ):
            game = GameResult.model_validate_json(text)
            found += [
                seat in game.failed_starts
                for seat in points(game)
                if game.players[seat] == Player(entry=entry.name, version=entry.version)
            ]
            if len(found) >= most:
                break
        return found[:most][::-1]

    # Rounds and games.

    def last_round(self) -> int:
        """Return the number of the last round that was planned, or 0."""
        return self._one("SELECT coalesce(max(round), 0) FROM blocks")

    def plan(self, number: int, tables: Iterable[tuple[str, ...]]) -> None:
        """Keep who meets whom in a round, before its first game.

        Args:
            number: The number of the round, which must be the next one.
            tables: The entries of each table, in the order of the first game's seats.

        Raises:
            LadderError: If it is not the next round.
        """
        with self._change():
            if number != self.last_round() + 1:
                message = f"round {number} is not the next one. Does another program use the file?"
                raise LadderError(message)
            for seats in tables:
                _ = self._db.execute(
                    "INSERT INTO blocks (round, seats) VALUES (?, ?)", (number, json.dumps(seats))
                )

    def blocks(self, number: int) -> dict[int, tuple[str, ...]]:
        """Return the tables of a round by the numbers of their blocks."""
        rows = self._db.execute(
            "SELECT block, seats FROM blocks WHERE round = ? ORDER BY block", (number,)
        ).fetchall()
        found = cast("list[tuple[int, str]]", rows)
        return {block: tuple(cast("list[str]", json.loads(seats))) for block, seats in found}

    def add(self, game: GameResult) -> None:
        """Keep the result of a game.

        Args:
            game: The game.

        Raises:
            LadderError: If its block is unknown, it is not planned like this, or it has a result
                already.
        """
        try:
            with self._change():
                table = self.blocks(game.round).get(game.block)
                if table is None:
                    message = f"block is unknown: round {game.round} has no block {game.block}"
                    raise LadderError(message)
                seats = tuple(player.entry for player in game.players)
                if game.game >= len(table) or seats != block_seats(table, game.game):
                    message = (
                        f"game {game.game} of block {game.block} is not planned "
                        f"for {', '.join(seats)}"
                    )
                    raise LadderError(message)
                before = [one for one in self.games(game.block) if one.game == game.game]
                attempt = len(before)
                # Only a fault of the computer lets a game be played again.
                if not all(one.host_failed for one in before):
                    message = f"game {game.game} of block {game.block} has a result already"
                    raise LadderError(message)
                _ = self._db.execute(
                    "INSERT INTO games VALUES (NULL, ?, ?, ?, ?, ?)",
                    (game.block, game.game, attempt, game.match_id, game.model_dump_json()),
                )
        except sqlite3.IntegrityError as error:
            message = f"the match {game.match_id} has a result already"
            raise LadderError(message) from error

    def strike(self, match_ids: Iterable[str], *, undo: bool = False) -> None:
        """Strike out games, so that they count for nobody (3.4 of the rules).

        A bot that is paused already stays so, whatever is struck.

        Args:
            match_ids: The identifiers of the matches. Those that are struck already stay so.
            undo: Let these games count again.

        Raises:
            LadderError: If a match is unknown. Nothing is changed then.
        """
        with self._change():
            for match_id in match_ids:
                if not self._one("SELECT count(*) FROM games WHERE match_id = ?", match_id):
                    message = f"there is no match {match_id!r} in this ladder"
                    raise LadderError(message)
                change = (
                    "DELETE FROM struck WHERE match_id = ?"
                    if undo
                    else "INSERT OR IGNORE INTO struck VALUES (?)"
                )
                _ = self._db.execute(change, (match_id,))

    def games(self, block: int | None = None) -> tuple[GameResult, ...]:
        """Return the games in the order of play, also those that are struck out.

        Args:
            block: Only those of this block. Without it, all of them.
        """
        if block is None:
            rows = self._texts("SELECT result FROM games ORDER BY number")
        else:
            rows = self._texts("SELECT result FROM games WHERE block = ? ORDER BY number", block)
        return tuple(map(GameResult.model_validate_json, rows))

    def counted(self) -> tuple[GameResult, ...]:
        """Return the games that are not struck out, in the order of play."""
        rows = self._texts("SELECT result FROM counted ORDER BY number")
        return tuple(map(GameResult.model_validate_json, rows))
