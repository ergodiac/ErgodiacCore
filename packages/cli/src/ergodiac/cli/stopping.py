"""Ends the bots before anything else, when the command is told to stop."""

import signal
import sys
import threading
from collections.abc import Callable, Generator
from contextlib import contextmanager
from types import FrameType
from typing import Never, cast, final
from weakref import WeakSet

from ergodiac.cli.problem import Stopped
from ergodiac.engine.supervisor import (
    BotProgram,
    Endable,
    JobLauncher,
    Launcher,
    Limits,
    PlainLauncher,
    Plan,
    Protections,
)

__all__ = ["bot_launcher"]

# Ctrl+C, the usual way to end a program, and a terminal that was closed. Windows lacks the last.
_SIGNALS = ("SIGINT", "SIGTERM", "SIGHUP")


@contextmanager
def bot_launcher(launcher: Launcher | None = None) -> Generator[Launcher]:
    """Return the launcher for the bots, and look after them until the end of the block.

    If the command is told to stop, the bots are ended at once. Then `Stopped` is raised, and later
    signals change nothing until the end of the block. Otherwise a second Ctrl+C could leave a bot
    behind, or lose the results.

    Args:
        launcher: How to start the bots. The usual way is the same on every computer: they are
            ordinary programs, and find the installed packages.
    """
    if launcher is None:
        launcher = JobLauncher() if sys.platform == "win32" else PlainLauncher()
    watch = _Watch(launcher)
    before: dict[int, Callable[[int, FrameType | None], object] | int | None] = {}
    try:
        # Only the main thread gets signals.
        if threading.current_thread() is threading.main_thread():
            for name in _SIGNALS:
                number = cast("int | None", getattr(signal, name, None))
                # A program that was started with `nohup` ignores the end of its terminal.
                if number is not None and signal.getsignal(number) is not signal.SIG_IGN:
                    before[number] = signal.signal(number, watch.stop)
        yield watch
    finally:
        for number, handler in before.items():
            _ = signal.signal(number, handler)


@final
class _Watch:
    """A launcher that remembers the bots that it has started."""

    def __init__(self, launcher: Launcher) -> None:
        self._launcher = launcher
        self._bots: WeakSet[Endable] = WeakSet()
        self._starting = False
        self._signal: int | None = None

    @property
    def name(self) -> str:
        return self._launcher.name

    @property
    def cores(self) -> int:
        return self._launcher.cores

    @property
    def protections(self) -> Protections:
        return self._launcher.protections

    def plan(self, program: BotProgram, limits: Limits, seat: int) -> Plan:
        """Plan a start. See `Launcher`."""
        # A signal waits until the supervisor has told us about the bot.
        self._starting = True
        try:
            return self._launcher.plan(program, limits, seat)
        except BaseException:
            self._done()
            raise

    def started(self, bot: Endable | None) -> None:
        """Remember the bot and handle any signal that came while it started."""
        try:
            self._launcher.started(bot)
        finally:
            if bot is not None:
                self._bots.add(bot)
            self._done()

    def _done(self) -> None:
        was_starting = self._starting
        self._starting = False
        if was_starting and self._signal is not None:
            self._end(self._signal)

    def stop(self, number: int, frame: FrameType | None) -> None:
        """Handle a signal."""
        del frame
        if self._signal is None:
            self._signal = number
            if not self._starting:
                self._end(number)

    def _end(self, number: int) -> Never:
        # On Windows, the system ends the bots together with this process.
        if sys.platform != "win32":
            for bot in self._bots:
                bot.end()
        raise Stopped(number)
