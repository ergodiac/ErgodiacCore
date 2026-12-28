"""Runs each bot as a program of its own, with threads that carry its lines."""

import subprocess
import threading
import time
from collections import deque
from collections.abc import Iterable, Sequence
from dataclasses import asdict, replace
from os import read
from pathlib import Path
from queue import SimpleQueue
from typing import IO, cast, final

from ergodiac.core.models import JsonObject
from ergodiac.engine.supervisor.facts import Fact, FactKind
from ergodiac.engine.supervisor.launch import (
    BotProgram,
    Launched,
    Launcher,
    Limits,
    Protections,
    is_own_fault,
)
from ergodiac.engine.supervisor.packages import Packages
from ergodiac.engine.supervisor.start import start

__all__ = [
    "EXTRA_LINES",
    "MAX_LINE",
    "MAX_LOG",
    "MAX_THROWN",
    "MAX_UNREAD",
    "ProcessSupervisor",
]

MAX_LINE = 65_536
"""The longest line from a bot, with its newline."""

EXTRA_LINES = 101
"""How many lines more than its requests a bot may write in a match."""

MAX_THROWN = 1 << 20
"""How many bytes of lines that were too long a bot may write in a match."""

MAX_UNREAD = 1 << 23
"""How many bytes may still wait for a bot when its time to answer is up."""

MAX_LOG = 1 << 20
"""How many bytes of standard error are kept."""

_CHUNK = 65_536
_SECOND = 1_000_000_000
# All times are from `perf_counter_ns`. On Windows, `monotonic_ns` may change only every 16 ms.
# How long to wait for a program that closed its output, or for output that a lost child holds.
_PATIENCE = 0.5


class _KeepError(Exception):
    """What a bot was sent cannot be kept."""


@final
class _Changes:
    """Tells the match loop that some bot has a new fact."""

    def __init__(self) -> None:
        self.condition = threading.Condition()
        self.count = 0

    def notify(self) -> None:
        """Say that something changed. The caller holds the condition."""
        self.count += 1
        self.condition.notify_all()


@final
class _ProcessBot:
    """One bot, and the threads that serve it.

    A reader takes the lines and notes the time. A writer sends, so that a bot which does not read
    holds nobody up. A third thread keeps what the bot writes to standard error, and a fourth waits
    for its end.
    """

    def __init__(self, changes: _Changes, copy: Path | None) -> None:
        self._changes = changes
        self._copy = copy
        self._launched: Launched | None = None
        self._facts: deque[Fact] = deque()
        self._final: Fact | None = None
        self._ending: int | None = None
        self._allowed = EXTRA_LINES
        self._unread = 0
        self._to_write: SimpleQueue[bytes | None] = SimpleQueue()
        self._log = bytearray()
        self._drained = threading.Event()
        self._log_ended = threading.Event()
        self._gone = threading.Event()
        self._threads: list[threading.Thread] = []
        self.started = time.perf_counter_ns()

    # What the match loop uses.

    @property
    def cpu_ns(self) -> int | None:
        return None if self._launched is None else self._launched.cpu_ns()

    def send(self, data: bytes, *, asks: bool = False) -> None:
        with self._changes.condition:
            self._allowed += asks
            self._unread += len(data)
        self._to_write.put(data)

    def poll(self, deadline: int) -> Fact | None:
        with self._changes.condition:
            if self._facts:
                if self._facts[0].at <= deadline:
                    return self._facts.popleft()
            elif self._final is not None:
                if self._final.at <= deadline:
                    return self._final
            elif self._ending is not None and self._ending <= deadline:
                return None  # It ended in time, and the reason will be known in a moment.
            if time.perf_counter_ns() < deadline:
                return None
        return self.judge_unread(deadline) or Fact("timeout", deadline)

    def judge_unread(self, at: int) -> Fact | None:
        with self._changes.condition:
            if self._unread <= MAX_UNREAD:
                return None
            self._finish("limit_exceeded", at, "it did not read what it was sent")
        self.end()
        return self._final

    def pause(self) -> None:
        if self._launched is not None and not self._gone.is_set():
            self._launched.pause()

    def resume(self) -> None:
        if self._launched is not None and not self._gone.is_set():
            self._launched.resume()

    def end(self) -> None:
        if self._launched is not None:
            self._launched.end()

    def take_log(self) -> bytes:
        with self._changes.condition:
            return bytes(self._log)

    # What the supervisor uses.

    def start(self, launcher: Launcher, program: BotProgram, limits: Limits, seat: int) -> None:
        try:
            self._start(launcher, program, limits, seat)
        finally:
            launcher.started(self if self._launched is not None else None)

    def _start(self, launcher: Launcher, program: BotProgram, limits: Limits, seat: int) -> None:
        try:
            plan = launcher.plan(program, limits, seat)
            self.started = time.perf_counter_ns()
            launched = start(plan)
        except OSError as error:
            with self._changes.condition:
                self._final = Fact(
                    "not_started",
                    time.perf_counter_ns(),
                    detail=error.strerror or str(error) or type(error).__name__,
                    by_bot=is_own_fault(error),
                )
            self._gone.set()
            return
        self._launched = launched
        process = launched.process
        pipes = cast("tuple[IO[bytes], ...]", (process.stdin, process.stdout, process.stderr))
        for work, *values in (
            (self._write, pipes[0]),
            (self._read, pipes[1], launched),
            (self._keep_log, pipes[2]),
            (self._await_end, launched),
        ):
            thread = threading.Thread(target=work, args=values, daemon=True)
            thread.start()
            self._threads.append(thread)

    def close_input(self) -> None:
        self._to_write.put(None)

    def wait_gone(self, until: int) -> bool:
        return self._gone.wait(max(0, until - time.perf_counter_ns()) / _SECOND)

    def join(self) -> None:
        # A thread is left behind only if a child has escaped and holds a pipe open.
        for thread in self._threads:
            thread.join(_PATIENCE)
        if self._launched is not None:
            self._launched.close()

    # The threads.

    def _finish(self, kind: FactKind, at: int, detail: str, *, by_bot: bool = True) -> None:
        """Set the last fact, unless there is one. The caller holds the condition."""
        if self._final is None:
            self._final = Fact(kind, at, detail=detail, by_bot=by_bot)
            self._changes.notify()

    def _add(self, kind: FactKind, line: bytes = b"") -> None:
        # The time is taken while the lock is held. So if the loop finds nothing at the deadline,
        # nothing can still turn up with an earlier time.
        with self._changes.condition:
            self._facts.append(Fact(kind, time.perf_counter_ns(), line))
            self._changes.notify()

    def _mark_ending(self) -> None:
        with self._changes.condition:
            if self._ending is None:
                self._ending = time.perf_counter_ns()
                self._changes.notify()

    def _too_much(self, lines: int, thrown: int) -> bool:
        with self._changes.condition:
            if lines <= self._allowed and thrown <= MAX_THROWN:
                return False
            self._finish("limit_exceeded", time.perf_counter_ns(), "it wrote too much")
            return True

    def _read(self, pipe: IO[bytes], launched: Launched) -> None:
        with pipe:
            if self._read_lines(pipe.fileno()):
                launched.end()
        self._drained.set()
        # Without its output, the bot can do nothing more.
        self._mark_ending()
        try:
            _ = launched.process.wait(_PATIENCE)
        except subprocess.TimeoutExpired:
            launched.end()

    def _read_lines(self, output: int) -> bool:
        """Read until the output closes, or until the bot has written too much, which gives True."""
        start = b""  # Of a line whose end has not come yet.
        skipping = False  # The line was reported as too long, and its rest is thrown away.
        lines = thrown = 0
        while chunk := read(output, _CHUNK):
            *whole, start = (start + chunk).split(b"\n")
            for line in whole:
                lines += not skipping
                if skipping or len(line) >= MAX_LINE:
                    thrown += len(line)
                    if not skipping:
                        self._add("too_long")
                    skipping = False
                elif not self._too_much(lines, thrown):
                    self._add("reply", line)
                if self._too_much(lines, thrown):
                    return True
            if len(start) >= MAX_LINE or skipping:
                if not skipping:
                    lines += 1
                    self._add("too_long")
                skipping = True
                thrown += len(start)
                start = b""
            if self._too_much(lines, thrown):
                return True
        return False

    def _write(self, pipe: IO[bytes]) -> None:
        try:
            with pipe:
                for data in self._outgoing():
                    left = memoryview(data)
                    while left:
                        left = left[pipe.write(left) :]
                    with self._changes.condition:
                        self._unread -= len(data)
        except OSError:
            pass  # The bot has ended, which the reader notices.
        except _KeepError as error:
            with self._changes.condition:
                self._finish("supervisor_failed", time.perf_counter_ns(), str(error))
            self.end()

    def _outgoing(self) -> Iterable[bytes]:
        """Take what the bot is sent, and keep a copy if somebody asked for it."""
        if self._copy is None:
            yield from iter(self._to_write.get, None)
            return
        try:
            with self._copy.open("xb", buffering=0) as copy:
                for data in iter(self._to_write.get, None):
                    left = memoryview(data)
                    while left:
                        left = left[copy.write(left) :]
                    yield data
        except OSError as error:
            message = f"what a bot was sent cannot be kept in {self._copy.name}: {error.strerror}"
            raise _KeepError(message) from None

    def _keep_log(self, pipe: IO[bytes]) -> None:
        with pipe:
            while chunk := read(pipe.fileno(), _CHUNK):
                with self._changes.condition:
                    self._log += chunk[: MAX_LOG - len(self._log)]
        self._log_ended.set()

    def _await_end(self, launched: Launched) -> None:
        code = launched.process.wait()
        self._mark_ending()
        launched.end()  # Its children.
        # The lines that are already in the pipe come first.
        _ = self._drained.wait(_PATIENCE)
        _ = self._log_ended.wait(_PATIENCE)
        try:
            limit = launched.broken_limit()
            failure = None if limit else launched.not_started(self.take_log())
        except OSError as error:
            limit, failure = None, (str(error), False)
        with self._changes.condition:
            at = self._ending or time.perf_counter_ns()
            if limit is not None:
                self._finish("limit_exceeded", at, limit)
            elif failure is not None:
                self._finish("not_started", at, failure[0], by_bot=failure[1])
            else:
                self._finish("exited", at, f"it ended with code {code}")
        self._to_write.put(None)
        self._gone.set()


@final
class ProcessSupervisor:
    """Runs the bots of one match as programs.

    Start it from a thread that lives as long as the match. On Linux, a bot can be set to end with
    its parent, and the system then means the thread that started it.
    """

    def __init__(
        self,
        programs: Sequence[BotProgram],
        launcher: Launcher,
        limits: Limits | None = None,
        *,
        copies: Path | None = None,
        packages: Packages | None = None,
    ) -> None:
        """Prepare to run some bots.

        Args:
            programs: The bots, in seat order.
            launcher: Plans how they start.
            limits: What each may use.
            copies: An empty folder for what each bot is sent, such as `bot0.jsonl`. An author can
                feed it to the bot again. It holds the bot's seed, so it is for nobody else.
            packages: What every bot may import, besides what comes with Python.
        """
        self._packages = packages
        shown = None if packages is None else packages.folder
        self._programs = tuple(replace(program, packages=shown) for program in programs)
        self._launcher = launcher
        self._limits = limits or Limits()
        self._copies = copies
        self._changes = _Changes()
        self._bots: list[_ProcessBot] = []

    @property
    def protections(self) -> Protections:
        """What holds in this match. See `Supervisor`."""
        holds, limits = self._launcher.protections, self._limits
        return replace(
            holds,
            memory=holds.memory and limits.memory_bytes is not None,
            processes=holds.processes and limits.processes is not None,
            own_core=holds.own_core and len(self._programs) <= self._launcher.cores,
        )

    @property
    def report(self) -> JsonObject:
        """How the bots are run. See `Supervisor`."""
        report: JsonObject = {
            "implementation": "python",
            "launcher": self._launcher.name,
            "protections": asdict(self.protections),
            "limits": asdict(self._limits),
        }
        if self._packages is not None:
            report["packages"] = self._packages.report
        return report

    def start(self) -> Sequence[_ProcessBot]:
        """Start every bot. See `Supervisor`."""
        for seat, program in enumerate(self._programs):
            copy = None if self._copies is None else self._copies / f"bot{seat}.jsonl"
            bot = _ProcessBot(self._changes, copy)
            self._bots.append(bot)
            bot.start(self._launcher, program, self._limits, seat)
        return self._bots

    def now(self) -> int:
        """The time. See `Supervisor`."""
        return time.perf_counter_ns()

    def changes(self) -> int:
        """A number that changes with every new fact. See `Supervisor`."""
        with self._changes.condition:
            return self._changes.count

    def wait(self, seen: int, until: int) -> None:
        """Wait for a new fact. See `Supervisor`."""
        with self._changes.condition:
            while self._changes.count == seen and (left := until - time.perf_counter_ns()) > 0:
                _ = self._changes.condition.wait(left / _SECOND)

    def stop(self, grace_ms: int) -> Sequence[bool]:
        """Stop every bot. See `Supervisor`."""
        for bot in self._bots:
            bot.resume()
            bot.close_input()
        until = time.perf_counter_ns() + grace_ms * 1_000_000
        forced = [not bot.wait_gone(until) for bot in self._bots]
        for bot in self._bots:
            bot.end()
        for bot in self._bots:
            bot.join()
        return forced
