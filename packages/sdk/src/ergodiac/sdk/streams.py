"""Finds out where the messages come from, and keeps the program's input and output for them."""

import io
import json
import os
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import BinaryIO, Final

__all__ = ["saved_messages", "take_streams"]

_BY_HAND: Final = """\
This bot waits for the messages of a match, which a program must send.
To play a match:             ergodiac match GAME {bot}
To repeat one step by step:  python {bot} bot0.jsonl    (the saved messages of a match)"""


def saved_messages() -> list[bytes] | None:
    """Read the messages from the file that was named when the bot was started by hand.

    Returns:
        The lines, or None if the messages come from the standard input.

    Raises:
        SystemExit: If the file cannot be used, or if a person started the bot without one.
    """
    if len(sys.argv) == 2 and sys.argv[1].endswith(".jsonl"):  # noqa: PLR2004  # reason: one argument
        file = Path(sys.argv[1])
        try:
            lines = file.read_bytes().splitlines()
        except OSError as error:
            sys.exit(f"{file} cannot be read: {error.strerror}")
        if not _is_hello(lines[:1]):
            sys.exit(f"{file} does not hold the messages that a bot was sent in a match.")
        return lines
    if sys.stdin.isatty():
        sys.exit(_BY_HAND.format(bot=Path(sys.argv[0]).name))
    return None


def _is_hello(lines: Iterable[bytes]) -> bool:
    try:
        return [json.loads(line)["type"] for line in lines] == ["hello"]
    except (ValueError, TypeError, LookupError):
        return False


def take_streams(*, connected: bool) -> tuple[BinaryIO, BinaryIO]:
    """Take the standard input and output away from the bot's own code.

    From then on, `print()` writes to the log, which is standard error, and `input()` fails at once.
    This also holds for the programs that the bot starts.

    Args:
        connected: Whether an engine is at the other end. If not, the bot's code keeps both.

    Returns:
        Where the messages come from, and where they go.
    """
    # Nothing may be flushed before the output is moved. So what the bot has already printed goes to
    # the log as well.
    source, sink = os.fdopen(os.dup(0), "rb"), os.fdopen(os.dup(1), "wb")
    if connected:
        os.dup2(2, 1)
        nothing = os.open(os.devnull, os.O_RDONLY)
        os.dup2(nothing, 0)
        os.close(nothing)
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            # The log is then the same on every system. Before Python 3.15, Windows uses an old
            # encoding, in which many characters fail. Its lines end in two characters.
            stream.reconfigure(
                line_buffering=True, encoding="utf-8", errors="backslashreplace", newline="\n"
            )
    return source, sink
