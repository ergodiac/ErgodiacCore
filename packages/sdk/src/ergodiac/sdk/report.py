"""Tells the author of a bot what went wrong, in the bot's log."""

import faulthandler
import sys
import traceback
from bdb import BdbQuit
from collections.abc import Generator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Final

from ergodiac.sdk.move import MoveError

__all__ = ["explain", "report", "watch"]

_HERE: Final = Path(__file__).parent
_MAX_ERROR: Final = 1000
_NO_KEYBOARD: Final = """\
During a match, no keyboard is connected. To use input() or breakpoint(), run the bot with the saved
messages of a match: python bot.py bot0.jsonl
"""


def explain(error: Exception) -> str:
    """Give the error in one line, as Python shows it at the end of a report."""
    if isinstance(error, MoveError):
        text = str(error)
    else:
        lines = traceback.format_exception_only(error)
        text = next((line for line in lines if not line.startswith(" ")), lines[-1]).strip()
    # Half of a surrogate pair would make the message invalid.
    return text.encode(errors="backslashreplace").decode()[:_MAX_ERROR]


def report(what: str, error: Exception) -> None:
    """Write an error to the log, without the lines of this package.

    Args:
        what: Which method failed.
        error: What it raised.
    """
    lines = [f"Your code failed in {what}.\n"]
    if isinstance(error, MoveError):
        lines.append(f"{error}\n")
    else:
        found = traceback.TracebackException.from_exception(error)
        _hide_this_package(found)
        lines.extend(found.format())
    if isinstance(error, EOFError | BdbQuit):
        lines.append(_NO_KEYBOARD)
    _ = sys.stderr.write("".join(lines))


def _hide_this_package(found: traceback.TracebackException) -> None:
    left = [found]
    while left:
        one = left.pop()
        kept = [frame for frame in one.stack if Path(frame.filename).parent != _HERE]
        one.stack = traceback.StackSummary.from_list(kept)
        others = [one.__cause__, one.__context__, *(one.exceptions or [])]
        left.extend(other for other in others if other is not None)


@contextmanager
def watch(limit_ms: float | None) -> Generator[None]:
    """Write to the log where the bot's code is when the time is up.

    Python does this from outside the bot's code, so it also works in an endless loop. The engine
    started its clock a little earlier, so an answer can be late without such a report.

    Args:
        limit_ms: The time in milliseconds, or None for no limit.
    """
    if limit_ms is not None:
        # A match can go on without the report, if there may be no more threads for example.
        with suppress(RuntimeError, ValueError, OverflowError):
            faulthandler.dump_traceback_later(limit_ms / 1000, file=2)
    try:
        yield
    finally:
        faulthandler.cancel_dump_traceback_later()
