"""Finds the bots that a user names, and gives every seat a bot."""

import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import final

from ergodiac.cli.bots import bot_source, check_file, check_files
from ergodiac.cli.files import is_file
from ergodiac.cli.problem import Problem
from ergodiac.core.boundary import Description
from ergodiac.engine import BotEntry

__all__ = ["RANDOM", "NamedBot", "find_bots"]

RANDOM = "random"
"""The name of the built-in bot, which plays random legal moves."""


@final
@dataclass(frozen=True, slots=True)
class NamedBot:
    """A bot that the user has named.

    Attributes:
        text: What to type to get it again.
        entry: The bot.
        file: The user's file, if only that file was copied and not its folder.
    """

    text: str
    entry: BotEntry
    file: Path | None = None


def find_bots(named: Sequence[str], about: Description, scratch: Path) -> tuple[NamedBot, ...]:
    """Find a bot for every seat. The seats that are left get the random bot.

    Args:
        named: What the user named: folders with a `bot.py`, `.py` files, or `random`.
        about: The game.
        scratch: An empty folder for the bots that have no folder of their own.

    Returns:
        The bots, in seat order.

    Raises:
        Problem: If there are too many, or one of them is not a bot.
    """
    if len(named) > about.max_players:
        message = f"{about.name} is for at most {about.max_players} players, not {len(named)}"
        raise Problem(message)
    missing = max(0, about.min_players - len(named))
    return tuple(
        _find(text, scratch / str(seat)) for seat, text in enumerate([*named, *[RANDOM] * missing])
    )


def _find(text: str, scratch: Path) -> NamedBot:
    path = Path(text)
    if text == RANDOM and not path.exists():
        scratch.mkdir()
        _ = (scratch / "bot.py").write_text(bot_source(RANDOM), encoding="utf-8")
        return NamedBot(text, BotEntry(name=RANDOM, folder=scratch))
    if path.name == "bot.py" and is_file(path):
        path = path.parent  # With the files beside it, which it may import.
    if path.is_dir():
        if not is_file(path / "bot.py"):
            message = f"the folder {path} has no bot.py"
            raise Problem(message)
        check_files(path)
        return NamedBot(text, BotEntry(name=path.resolve().name or "bot", folder=path))
    if path.suffix != ".py" or not is_file(path):
        message = (
            f"there is no bot {text!r} here. A bot is a folder with a bot.py, one .py file, "
            f"or {RANDOM}. This creates one: ergodiac new mybot"
        )
        raise Problem(message)
    check_file(path)
    # The file may lie among many others that have nothing to do with it, so it gets its own folder.
    scratch.mkdir()
    try:
        _ = shutil.copyfile(path, scratch / path.name)
    except OSError as error:
        message = f"{path} cannot be read: {error.strerror or error}"
        raise Problem(message) from error
    entry = BotEntry(name=path.stem, folder=scratch, command=("python", path.name))
    return NamedBot(text, entry, path)
