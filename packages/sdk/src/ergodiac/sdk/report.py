"""Tells the author of a bot what went wrong, in the bot's log."""

import faulthandler
import json
import threading
import traceback
from collections.abc import Generator, Mapping
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any, Final, final

from ergodiac.sdk.errors import BotError
from ergodiac.sdk.streams import write_all

__all__ = ["Log", "explain"]

_HERE: Final = Path(__file__).parent
_MAX_ERROR: Final = 1000
_NO_KEYBOARD: Final = """\
During a match, no keyboard is connected. To use input() or breakpoint(), run the bot with the saved
messages of a match: python -m ergodiac.sdk bot.py bot0.jsonl
"""


def explain(error: BaseException) -> str:
    """Give the error in one line, as Python shows it at the end of a report."""
    if isinstance(error, BotError):
        text = str(error)
    else:
        try:
            lines = traceback.format_exception_only(error)
            text = next((line for line in lines if not line.startswith(" ")), lines[-1]).strip()
        except Exception:  # noqa: BLE001  # reason: the bot may have damaged what this needs
            text = type(error).__name__
    # Half of a surrogate pair would make the message invalid.
    return text.encode(errors="backslashreplace").decode()[:_MAX_ERROR]


@final
class Log:
    """The bot's log. It works even if the bot has closed or replaced `sys.stderr`.

    Nothing here raises an error, because a report must never end the bot.
    """

    def __init__(self, file: int, *, connected: bool) -> None:
        """Prepare the log.

        Args:
            file: The number of the file, which belongs to the log alone.
            connected: Whether an engine is at the other end, and not a person.
        """
        self._file = file
        self._connected = connected

    def write(self, text: str) -> None:
        """Write one or more whole lines."""
        with suppress(OSError):  # Nobody reads the log.
            write_all(self._file, text.encode(errors="backslashreplace"))

    def report(self, what: str, error: BaseException) -> None:
        """Write an error, without the lines of this package.

        Args:
            what: Which method failed.
            error: What it raised.
        """
        if isinstance(error, BotError):
            text = f"{error}\n"
        else:
            try:
                found = traceback.TracebackException.from_exception(error)
                _hide_this_package(found)
                text = "".join(found.format())
            except Exception:  # noqa: BLE001  # reason: the bot may have damaged what this needs
                text = f"{explain(error)}\n"
        if self._connected and _wants_keyboard(error):
            text += _NO_KEYBOARD
        self.write(f"Your code failed in {what}.\n{text}")

    def notice(self, event: Mapping[str, Any], steps: Mapping[int, int]) -> None:
        """Write a notice from the engine, such as that a move was refused.

        Args:
            event: The event. Its kind starts with `ergodiac.`.
            steps: The step of each request.
        """
        kind, payload = event["kind"], event.get("payload", {})
        if kind != "ergodiac.invalid":  # A newer engine says something else.
            self.write(f"The engine says {kind}: {json.dumps(payload)}\n")
            return
        number, applied = payload.get("request_id"), payload.get("applied")
        where = f"step {steps[number]}" if number in steps else f"request {number}"
        instead = "Nothing" if applied is None else json.dumps(applied)
        self.write(
            f"The engine did not use a move from your bot in {where}, because of"
            f" {payload.get('code')}: {payload.get('reason')}. {instead} was played instead.\n"
        )

    @contextmanager
    def watch(self, limit_ms: float) -> Generator[None]:
        """Write where the bot's code is when the time is up.

        Python does this from outside the bot's code, so it also works in an endless loop. The
        engine started its clock a little earlier, so an answer can be late without such a report.

        Args:
            limit_ms: The time in milliseconds. A person has no limit.
        """
        if self._connected:
            # A match can go on without the report, if there may be no more threads for example.
            with suppress(RuntimeError, ValueError, OverflowError):
                faulthandler.dump_traceback_later(limit_ms / 1000, file=self._file)
        try:
            yield
        finally:
            faulthandler.cancel_dump_traceback_later()

    def write_later(self, seconds: float, text: str) -> threading.Timer:
        """Write something after a time, unless the timer that this returns is cancelled."""
        timer = threading.Timer(seconds, self.write, [text])
        timer.daemon = True
        with suppress(RuntimeError):  # There may be no more threads.
            timer.start()
        return timer


def _wants_keyboard(error: BaseException) -> bool:
    """Say whether the code read the empty input, or the debugger did and gave up."""
    last = None
    for frame, _ in traceback.walk_tb(error.__traceback__):
        last = frame.f_globals.get("__name__")
    return isinstance(error, EOFError) or last in {"bdb", "pdb"}


def _hide_this_package(found: traceback.TracebackException) -> None:
    left = [found]
    while left:
        one = left.pop()
        kept = [frame for frame in one.stack if Path(frame.filename).parent != _HERE]
        one.stack = traceback.StackSummary.from_list(kept)
        others = [one.__cause__, one.__context__, *(one.exceptions or [])]
        left.extend(other for other in others if other is not None)
