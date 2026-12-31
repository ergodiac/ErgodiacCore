"""Plays matches again in new Python processes, to see whether they give the same answers."""

import contextlib
import hashlib
import importlib
import json
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Sequence
from pathlib import Path
from typing import IO, Self, cast, final

from pydantic import BaseModel, TypeAdapter

from ergodiac.core.boundary import GameError
from ergodiac.core.env.game import GameClass
from ergodiac.core.local import GameSide
from ergodiac.core.models import JsonObject
from ergodiac.engine.check.report import Steps
from ergodiac.engine.check.table import Table, is_position, send

__all__ = ["Again", "main"]

# The order of a small set is often the same by chance, so try more than one.
_HASH_SEEDS = ("1", "2", "3")
_MOST_SECONDS = 60
# A longer run has more matches to play again. The usual ratio is the same.
_FOR_EACH_SECOND = 6


class Match(BaseModel):
    """The commands of a match to play again, with a digest of each answer."""

    commands: tuple[str, ...]
    digests: tuple[str, ...]


class Task(BaseModel):
    """What a new process must do."""

    module: str
    name: str
    config: JsonObject
    described: str
    matches: tuple[Match, ...]


class _Answer(BaseModel):
    """What a new process found.

    Attributes:
        missing: Why the game could not be loaded.
        described: Whether the description was the same.
        different: The match that differed first, and the number of its first different answer.
    """

    missing: str | None = None
    described: bool = True
    different: tuple[int, int] | None = None


_ANSWER = TypeAdapter(_Answer)


def digest(answer: bytes) -> str:
    """Shorten an answer to something that is quick to compare."""
    return hashlib.sha256(answer).hexdigest()


def _first_difference(game: GameClass, match: Match) -> int | None:
    side = GameSide(game)
    for i, command in enumerate(match.commands):
        try:
            answer = send(side, command.encode())
        except GameError:
            return i
        if digest(answer) != match.digests[i]:
            return i
    return None


def _answer(task: Task) -> _Answer:
    try:
        found = cast("object", importlib.import_module(task.module))
        for part in task.name.split("."):
            found = cast("object", getattr(found, part))
        game = cast("GameClass", found)
        side = GameSide(game)
    except (Exception, SystemExit) as error:  # noqa: BLE001  # reason: importing a module can fail in any way
        return _Answer(missing=f"{type(error).__name__}: {error}")
    command = json.dumps({"call": "describe", "config": task.config}).encode()
    described = side.exchange(command)
    different = [
        (first, number)
        # In the other order, a match that depends on what an earlier one left behind will differ.
        for number, match in reversed(list(enumerate(task.matches)))
        if (first := _first_difference(game, match)) is not None
    ]
    shortest = min(different, default=None)
    return _Answer(
        described=digest(described) == task.described,
        different=None if shortest is None else (shortest[1], shortest[0]),
    )


def main() -> None:
    """Do the task on standard input, and write the answer to standard output."""
    task = Task.model_validate_json(sys.stdin.buffer.read())
    # A game that prints must not disturb the answer.
    out, sys.stdout = sys.stdout, sys.stderr
    _ = out.write(_answer(task).model_dump_json())
    _ = cast("object", out.flush())


@final
class Again:
    """New Python processes that wait for matches to play again.

    They start at once, because starting takes longer than playing. Use it in a `with` statement.
    """

    def __init__(self, game: GameClass) -> None:
        """Start the processes, if they can find the game.

        Args:
            game: The game's class.
        """
        self._game = game
        self._played: Sequence[Table] = ()
        self.missing: str | None = None
        # Whether a new process should have found the game but could not load it.
        self.failed = False
        self._processes: list[tuple[subprocess.Popen[bytes], IO[bytes]]] = []
        self._resources = contextlib.ExitStack()
        if game.__module__ == "__main__" or "<locals>" in game.__qualname__:
            self.missing = (
                "a new process cannot import the game. Define its class at the top of a module"
            )
            return
        # This process may find the game through its own folder, which the new ones do not run in.
        path = os.pathsep.join(str(Path(entry).absolute()) for entry in [*sys.path, ""])
        code = "from ergodiac.engine.check.process import main; main()"
        own = os.environ.get("PYTHONHASHSEED")
        with contextlib.ExitStack() as startup:
            for hash_seed in _HASH_SEEDS:
                # An already finished worker's answer can be read without waiting on a pipe.
                output = startup.enter_context(tempfile.TemporaryFile())
                process = subprocess.Popen(  # noqa: S603  # reason: it runs this module in the same Python, with no outside text
                    [sys.executable, "-c", code],
                    stdin=subprocess.PIPE,
                    stdout=output,
                    stderr=subprocess.DEVNULL,
                    # A game must not depend on the folder that it runs in.
                    cwd=tempfile.gettempdir(),
                    env={
                        **os.environ,
                        "PYTHONPATH": path,
                        "PYTHONHASHSEED": f"{hash_seed}0" if own == hash_seed else hash_seed,
                    },
                )
                _ = startup.callback(process.wait)
                _ = startup.callback(process.kill)
                if process.stdin is not None:
                    _ = startup.callback(process.stdin.close)
                self._processes.append((process, output))
            self._resources = startup.pop_all()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *error: object) -> None:
        self._resources.close()

    def send(self, config: JsonObject, described: bytes, played: Sequence[Table]) -> None:
        """Give each process the matches to play. They play at the same time as this process.

        Args:
            config: The settings that the caller gave.
            described: The answer to `describe` in this process.
            played: The matches.
        """
        self._played = played
        task = Task(
            module=self._game.__module__,
            name=self._game.__qualname__,
            config=config,
            described=digest(described),
            matches=tuple(
                Match(
                    commands=tuple(command.decode() for command, _ in table.log),
                    digests=tuple(digest(answer) for _, answer in table.log),
                )
                for table in played
            ),
        )
        data = task.model_dump_json().encode()
        for process, _ in self._processes:
            if process.stdin is not None:
                # A process that has stopped already is noticed in `difference`.
                with contextlib.suppress(OSError):
                    _ = process.stdin.write(data)
                with contextlib.suppress(OSError):
                    process.stdin.close()
                process.stdin = None

    def difference(self, seconds: float | None = None) -> Steps | None:
        """Wait for the processes.

        Args:
            seconds: How long the caller gave the checker.

        Returns:
            The shortest match that went differently, or None. `missing` then says why, if a
            process could not play.

        Raises:
            GameError: If the game describes itself differently.
        """
        if not self._played or self.missing is not None:
            return None
        most = max(_MOST_SECONDS, _FOR_EACH_SECOND * (seconds or 0))
        until = time.monotonic() + most
        found: list[Steps] = []
        for process, output in self._processes:
            try:
                _ = process.wait(timeout=max(0, until - time.monotonic()))
                _ = output.seek(0)
                answer = _ANSWER.validate_json(output.read())
            except (subprocess.TimeoutExpired, ValueError, OSError):
                self.missing = "the new process stopped, or took too long"
                continue
            if answer.missing is not None:
                self.missing = f"a new process could not import the game: {answer.missing}"
                self.failed = True
            elif not answer.described:
                message = "the game describes itself differently in a new process"
                raise GameError(message)
            elif answer.different is not None:
                number, sent = answer.different
                table = self._played[number]
                positions = sum(is_position(command) for command, _ in table.log[: sent + 1])
                whole = table.steps()
                replies = whole.replies[: max(positions - 1, 0)]
                found.append(Steps(whole.players, whole.seed, replies))
        return min(found, key=lambda steps: len(steps.replies), default=None)
