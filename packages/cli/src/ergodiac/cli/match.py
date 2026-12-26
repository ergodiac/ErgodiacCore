"""`ergodiac match`: play a match between bots on this computer."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import cast

from ergodiac.cli.find import find_game, printable
from ergodiac.cli.play import new_folder, play
from ergodiac.cli.problem import Problem
from ergodiac.cli.seats import seat_bots
from ergodiac.cli.summary import show_match
from ergodiac.core.boundary import GameError
from ergodiac.core.local import connect

__all__ = ["add_arguments", "run"]

_NOTE = (
    "Note: bots run as ordinary programs here, and can read your files. "
    "Use only bots that you trust."
)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments of `ergodiac match`."""
    parser.epilog = (
        "The exit status is 0 if the match has a result, 1 if it has none, because a bot did not "
        "start or the game failed, and 2 if the command was wrong."
    )
    _ = parser.add_argument("game", help="a name, or a place such as mygame.py:MyGame")
    _ = parser.add_argument(
        "bots",
        nargs="*",
        metavar="bot",
        help="a folder with a bot.py, one .py file, or random. A seat that is left gets random",
    )


def run(options: argparse.Namespace) -> int:
    """Run `ergodiac match`."""
    name = cast("str", options.game)
    game = find_game(name)
    try:
        about = connect(game).description
    except (GameError, ValueError) as error:
        message = f"the game {name} does not work: {printable(str(error))}"
        raise Problem(message) from error
    with TemporaryDirectory(prefix="ergodiac-", ignore_cleanup_errors=True) as scratch:
        bots = seat_bots(cast("list[str]", options.bots), about, Path(scratch))
        folder = new_folder(Path("matches"))
        played = play(game, bots, folder)
    show_match(played, about)
    print(f"Replay and logs: {folder}")
    print(_NOTE)
    return 0 if played.result.outcome is not None else 1
