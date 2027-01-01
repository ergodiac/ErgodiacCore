"""Identify errors that affect only one bot of a ladder."""

from collections.abc import Generator
from contextlib import contextmanager
from typing import Final

from ergodiac.cli.problem import Problem
from ergodiac.core.bots import BotFilesError

__all__ = ["BotReadError", "read_bot"]


class BotReadError(Exception):
    """A named bot could not be read."""

    def __init__(self, name: str, error: OSError | BotFilesError | Problem) -> None:
        """Keep the original error for the strict start of a ladder."""
        if isinstance(error, BotFilesError):
            error = Problem(f"the bot {name} cannot be used: {error}")
        super().__init__(str(error))
        self.name: Final = name
        self.error: Final = error


@contextmanager
def read_bot(name: str) -> Generator[None]:
    """Distinguish reading a bot from work on the ladder or match itself."""
    try:
        yield
    except (OSError, BotFilesError, Problem) as error:
        raise BotReadError(name, error) from error
