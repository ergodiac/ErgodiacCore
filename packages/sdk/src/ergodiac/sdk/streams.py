"""Keeps the input and output of the program for messages, so that `print` does no harm."""

import io
import os
import sys
from dataclasses import dataclass
from typing import BinaryIO, NoReturn, final

__all__ = ["Streams", "take_streams", "write_all"]


@final
@dataclass(frozen=True, slots=True)
class Streams:
    """Private copies, which the bot's own code cannot close or change.

    Attributes:
        source: Where the messages come from.
        output: The number of the file to which the answers go.
        log: The number of the file for the log.
    """

    source: BinaryIO
    output: int
    log: int


def write_all(file: int, data: bytes) -> None:
    """Write to a file by its number. Nothing stays in a buffer.

    Raises:
        OSError: If nobody reads any more.
    """
    left = memoryview(data)
    while left:
        left = left[os.write(file, left) :]


def take_streams(*, connected: bool) -> Streams:
    """Take the standard input and output away from the bot's own code.

    From then on, `print()` writes to the log, which is standard error, and `input()` fails at once.
    This also holds for the programs that the bot starts. `breakpoint()` fails as well.

    Args:
        connected: Whether an engine is at the other end. If not, the bot's code keeps both.

    Returns:
        The private copies.
    """
    try:
        log = os.dup(2)
    except OSError:  # There is no standard error, so nobody reads the log.
        _replace(2, os.O_WRONLY)
        log = os.dup(2)
    # Nothing may be flushed before the output is moved. So what the bot has already printed goes to
    # the log as well.
    source, output = os.fdopen(os.dup(0), "rb"), os.dup(1)
    if connected:
        os.dup2(2, 1)
        _replace(0, os.O_RDONLY)
        sys.breakpointhook = _no_debugger
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper) and not stream.closed:
            # The log is then the same on every system. Before Python 3.15, Windows uses an old
            # encoding, in which many characters fail. Its lines end in two characters.
            stream.reconfigure(
                line_buffering=True, encoding="utf-8", errors="backslashreplace", newline="\n"
            )
    return Streams(source, output, log)


def _no_debugger(*_args: object, **_settings: object) -> NoReturn:
    message = "breakpoint() needs a keyboard"
    raise EOFError(message)


def _replace(number: int, mode: int) -> None:
    """Put an empty file in the place of a standard one."""
    nothing = os.open(os.devnull, mode)
    if nothing != number:
        os.dup2(nothing, number)
        os.close(nothing)
