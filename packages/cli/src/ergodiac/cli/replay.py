"""`ergodiac replay`: show a replay step by step."""

import argparse
import errno
import os
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import cast

from ergodiac.cli.play import REPLAY
from ergodiac.cli.problem import Problem
from ergodiac.core.replay import ReplayError
from ergodiac.core.replay_file import read_replay
from ergodiac.viewers.text import clean, text_view

__all__ = ["add_arguments", "run"]


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments of `ergodiac replay`."""
    parser.epilog = "The exit status is 1 if the file is damaged."
    _ = parser.add_argument("file", type=Path, help="a replay, or the folder of a match")
    _ = parser.add_argument(
        "--player", type=int, metavar="N", help="show only what player N could see, from 0"
    )
    _ = parser.add_argument(
        "--full",
        action="store_true",
        help="show the whole state in every step and the random draws, and never shorten a value",
    )


def run(options: argparse.Namespace) -> int:
    """Run `ergodiac replay`."""
    file = cast("Path", options.file)
    if file.is_dir():
        if not (file / REPLAY).is_file():
            message = f"{clean(str(file))} is a folder without a {REPLAY}"
            raise Problem(message)
        file /= REPLAY
    shown = clean(str(file))
    try:
        replay = read_replay(file)
        lines = text_view(
            replay,
            player=cast("int | None", options.player),
            full=cast("bool", options.full),
        )
    except OSError as error:
        message = f"{shown} cannot be read: {error.strerror or error}"
        raise Problem(message) from error
    except ReplayError as error:
        message = f"{shown} cannot be shown: {clean(str(error))}"
        raise Problem(message) from error
    _print(lines)
    return 1 if replay.verdict == "damaged" else 0


def _print(lines: Iterable[str]) -> None:
    """Print lines until the end, or until nobody reads them, as with `| head`."""
    try:
        for line in lines:
            print(line)
        _ = cast("object", sys.stdout.flush())
    except OSError as error:
        # Python writes what is left when it stops, which would fail again.
        _ = os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        # Windows reports a closed pipe as EINVAL.
        if error.errno not in {errno.EPIPE, errno.EINVAL}:
            message = f"the text cannot be written: {error.strerror}"
            raise Problem(message) from error
