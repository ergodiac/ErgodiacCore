"""Finds the bots that a user names, and gives every seat a bot."""

import shutil
from collections.abc import Sequence
from pathlib import Path

from ergodiac.cli.bots import bot_source, check_file, check_files
from ergodiac.cli.problem import Problem
from ergodiac.core.boundary import Description
from ergodiac.engine import BotEntry

__all__ = ["RANDOM", "seat_bots"]

RANDOM = "random"
"""The name of the built-in bot, which plays random legal moves."""


def seat_bots(named: Sequence[str], about: Description, scratch: Path) -> tuple[BotEntry, ...]:
    """Give every seat a bot. The seats that are left get the random bot.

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
        _entry(text, scratch / str(seat)) for seat, text in enumerate([*named, *[RANDOM] * missing])
    )


def _entry(text: str, scratch: Path) -> BotEntry:
    path = Path(text)
    if text == RANDOM and not path.exists():
        scratch.mkdir()
        _ = (scratch / "bot.py").write_text(bot_source(RANDOM), encoding="utf-8")
        return BotEntry(name=RANDOM, folder=scratch)
    if path.is_dir():
        if not (path / "bot.py").is_file():
            message = f"the folder {path} has no bot.py"
            raise Problem(message)
        check_files(path)
        return BotEntry(name=path.resolve().name or "bot", folder=path)
    if path.suffix != ".py" or not path.is_file():
        message = (
            f"there is no bot {text!r} here. A bot is a folder with a bot.py, one .py file, "
            f"or {RANDOM}. This creates one: ergodiac new mybot"
        )
        raise Problem(message)
    check_file(path)
    # The file may lie among many others that have nothing to do with it, so it gets its own folder.
    scratch.mkdir()
    _ = shutil.copy(path, scratch / path.name)
    name = path.resolve().parent.name if path.stem == "bot" else path.stem
    return BotEntry(name=name or "bot", folder=scratch, command=("python", path.name))
