"""Keeps the input and output of the program for messages, so that `print` does no harm."""

import io
import os
import sys
from typing import BinaryIO

__all__ = ["take_streams"]


def take_streams() -> tuple[BinaryIO, BinaryIO]:
    """Take the standard input and output away from the bot's own code.

    From then on, `print()` writes to the log, which is standard error, and `input()` fails at once.
    This also holds for the programs that the bot starts.

    Returns:
        Where the messages come from, and where they go.
    """
    # Nothing may be flushed before the output is moved. So what the bot has already printed goes to
    # the log as well.
    source, sink = os.fdopen(os.dup(0), "rb"), os.fdopen(os.dup(1), "wb")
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
