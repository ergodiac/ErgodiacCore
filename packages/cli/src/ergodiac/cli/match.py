"""`ergodiac match`: play a match between bots on this computer."""

import argparse
import json
import re
import secrets
import sys
from contextlib import nullcontext, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import cast

from ergodiac.cli.find import find_game, printable
from ergodiac.cli.play import new_folder
from ergodiac.cli.problem import Problem
from ergodiac.cli.seats import find_bots
from ergodiac.cli.series import Series, as_data, play_series, show_series, why
from ergodiac.cli.stopping import bot_launcher
from ergodiac.cli.summary import show_match
from ergodiac.core.boundary import Description, GameError
from ergodiac.core.local import connect
from ergodiac.engine.supervisor import Launcher

__all__ = ["add_arguments", "run"]

_NOTE = (
    "Note: bots run as ordinary programs here, and can read your files. "
    "Use only bots that you trust."
)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments of `ergodiac match`."""
    parser.epilog = (
        "The exit status is 0 if every match has a result, 1 if one has none, because a bot did "
        "not start or the game failed, and 2 if the command was wrong."
    )
    _ = parser.add_argument("game", help="a name, or a place such as mygame.py:MyGame")
    _ = parser.add_argument(
        "bots",
        nargs="*",
        metavar="bot",
        help="a folder with a bot.py, one .py file, or random. A seat that is left gets random",
    )
    _ = parser.add_argument(
        "--matches",
        type=_count,
        default=1,
        metavar="N",
        help="play N matches, in which the bots swap seats, and count who won",
    )
    _ = parser.add_argument(
        "--seed", type=_seed, help="repeat a match: the seed that it printed, or that of a replay"
    )
    _ = parser.add_argument(
        "--json", action="store_true", help="print JSON. Its format is not stable yet"
    )
    _ = parser.add_argument(
        "--show-log", action="store_true", help="print all that the bots wrote, such as by print()"
    )


def _seed(text: str) -> str:
    if not re.fullmatch(r"[0-9a-fA-F]{1,64}", text):
        message = "a seed is up to 64 of the digits 0 to 9 and a to f"
        raise argparse.ArgumentTypeError(message)
    return text.lower()


def _count(text: str) -> int:
    if not re.fullmatch(r"0*[1-9][0-9]{0,5}", text):
        message = "it must be a whole number from 1 to 999999"
        raise argparse.ArgumentTypeError(message)
    return int(text)


def run(options: argparse.Namespace) -> int:
    """Run `ergodiac match`."""
    # The block goes on until the results are printed, so that a second Ctrl+C does not lose them.
    with bot_launcher() as launcher:
        series = _show(options, launcher)
        if series.stopped is not None:
            raise series.stopped  # `main` says why, and knows the exit status.
        return 0 if series.matches[-1].played.result.outcome is not None else 1


def _show(options: argparse.Namespace, launcher: Launcher) -> Series:
    as_json = cast("bool", options.json)
    seed = cast("str | None", options.seed) or secrets.token_hex(4)
    try:
        # What a game prints must not end up in the document.
        with redirect_stdout(sys.stderr) if as_json else nullcontext():
            series, about, folder = _play(options, seed, launcher)
    except (Problem, KeyboardInterrupt, OSError) as error:
        if as_json:
            print(json.dumps({"error": why(error)}))
        raise
    if as_json:
        print(json.dumps(as_data(series, about), indent=2))
        return series
    if series.asked == 1:
        show_match(series.matches[0].played, about, whole_logs=cast("bool", options.show_log))
        print(f"Seed: {seed}. To play it again, add --seed {seed}")
    else:
        show_series(series, about)
    print(f"Replay and logs: {folder}")
    return series


def _play(
    options: argparse.Namespace, seed: str, launcher: Launcher
) -> tuple[Series, Description, Path]:
    """Play the matches. Return them with the game and the folder where everything is."""
    name, count = cast("str", options.game), cast("int", options.matches)
    if cast("bool", options.show_log) and (cast("bool", options.json) or count > 1):
        message = "--show-log shows one match. Leave out --matches and --json"
        raise Problem(message)
    game = find_game(name)
    try:
        about = connect(game).description
    except (GameError, ValueError) as error:
        message = f"the game {name} does not work: {printable(str(error))}"
        raise Problem(message) from error
    with TemporaryDirectory(prefix="ergodiac-", ignore_cleanup_errors=True) as scratch:
        bots = find_bots(cast("list[str]", options.bots), about, Path(scratch))
        folder = new_folder(Path("matches"))
        print(_NOTE, file=sys.stderr, flush=True)
        series = play_series(game, bots, seed, count, folder, launcher=launcher, typed=name)
    return series, about, folder
