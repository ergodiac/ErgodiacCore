"""`ergodiac new`: create a bot that already plays."""

import argparse
from pathlib import Path
from typing import cast

from ergodiac.cli.bots import bot_source, check_name
from ergodiac.cli.find import find_game
from ergodiac.cli.problem import Problem
from ergodiac.cli.shell import command

__all__ = ["add_arguments", "run"]


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments of `ergodiac new`."""
    _ = parser.add_argument("bot", type=Path, help="the folder to create, such as mybot")
    _ = parser.add_argument(
        "--game", help="the game that it is for: a name, or a place such as mygame.py:MyGame"
    )


def run(options: argparse.Namespace) -> int:
    """Run `ergodiac new`."""
    folder = cast("Path", options.bot)
    game = cast("str | None", options.game)
    check_name(folder.name)
    source = bot_source(folder.name, None if game is None else find_game(game).properties.name)
    file = folder / "bot.py"
    try:
        # A folder that exists already is refused, so nothing is ever overwritten.
        folder.mkdir()
        with file.open("x", encoding="utf-8") as new:
            _ = new.write(source)
    except FileExistsError:
        message = f"{folder} exists already. Choose another name"
        raise Problem(message) from None
    except FileNotFoundError:
        message = f"the folder {folder.parent} does not exist. Create it first"
        raise Problem(message) from None
    except OSError as error:
        message = f"{file} cannot be created: {error.strerror}"
        raise Problem(message) from error
    print(f"Created {file}. It plays random legal moves.")
    print(f"The rules:  {command('games', *([] if game is None else [game]))}")
    print(f"Play it:    {command('match', game or 'GAME', str(folder))}")
    return 0
