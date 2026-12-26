"""Plays a match, and finds out what the author of a bot wants to know about it."""

import itertools
import os
import sys
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import final

from ergodiac.cli.find import printable
from ergodiac.cli.problem import Problem
from ergodiac.core.boundary import Description
from ergodiac.core.env.game import GameClass
from ergodiac.core.local import connect
from ergodiac.core.replay import ActionRecord, Replay, Result
from ergodiac.core.replay_file import read_replay
from ergodiac.core.seeds import MasterSeed
from ergodiac.engine import BotEntry, MatchRequest, run_match
from ergodiac.engine.supervisor import JobLauncher, PlainLauncher

__all__ = ["REPLAY", "Failure", "Played", "new_folder", "play"]

REPLAY = "replay.jsonl"
_ENDED = {"crash", "limit_exceeded"}
# How the match loop starts a note about a bot that did not start.
_NOT_STARTED = "a bot did not start: "


@final
@dataclass(frozen=True, slots=True)
class Failure:
    """One request that a bot failed, or its start.

    Attributes:
        seat: The player.
        step: The step in which it was asked, or None if the bot did not start.
        code: The kind of failure, as in the rules for a match.
        cause: What went wrong.
        effect: What it cost.
    """

    seat: int
    step: int | None
    code: str
    cause: str
    effect: str


@final
@dataclass(frozen=True, slots=True)
class Played:
    """One match that was played.

    Attributes:
        names: The bots, in seat order.
        result: How it ended.
        steps: How many steps were played.
        seconds: How long it took, with the start of the bots.
        slowest_ms: The time of each bot's slowest answer, or None if it was never asked.
        failures: What went wrong with a bot, in order.
        notes: What else went wrong, such as a mistake in the game.
        logs: What each bot wrote, with short paths for its own files.
        folder: Where the replay and the logs are.
    """

    names: tuple[str, ...]
    result: Result
    steps: int
    seconds: float
    slowest_ms: tuple[float | None, ...]
    failures: tuple[Failure, ...]
    notes: tuple[str, ...]
    logs: tuple[str, ...]
    folder: Path


def new_folder(parent: Path) -> Path:
    """Create the next folder with a number, such as `matches/0001`."""
    try:
        parent.mkdir(exist_ok=True)
        used = [int(path.name) for path in parent.iterdir() if path.name.isdecimal()]
        for number in itertools.count(max(used, default=0) + 1):
            folder = parent / f"{number:04}"
            try:
                folder.mkdir()
            except FileExistsError:  # Another match has just taken it.
                continue
            return folder
    except OSError as error:
        message = f"no folder for the match can be created in {parent}: {error.strerror}"
        raise Problem(message) from error
    raise AssertionError  # The count never ends.


def play(
    game: GameClass, bots: Sequence[BotEntry], folder: Path, seed: MasterSeed | None = None
) -> Played:
    """Play one match.

    Args:
        game: The game.
        bots: The bots, in seat order. They get the usual limits of an event.
        folder: An empty folder for the replay and the logs.
        seed: The master seed, or None for a new one.

    Returns:
        What happened.

    Raises:
        Problem: If the match cannot be played.
    """
    # The same on every computer: bots are ordinary programs, and find the installed packages.
    launcher = JobLauncher() if sys.platform == "win32" else PlainLauncher()
    request = MatchRequest(bots=tuple(bots))
    host = connect(game)
    file = folder / REPLAY
    began = time.perf_counter()
    try:
        report = run_match(request, host, file, seed=seed, launcher=launcher, author_files=folder)
        replay = read_replay(file)
    except (ValueError, OSError) as error:
        message = f"the match cannot be played: {error}"
        raise Problem(message) from error
    return Played(
        names=tuple(bot.name for bot in request.bots),
        result=report.result,
        steps=report.steps,
        seconds=time.perf_counter() - began,
        slowest_ms=_slowest(replay, len(request.bots)),
        failures=(*_not_started(report.result), *_failures(replay, request, host.description)),
        notes=tuple(
            printable(note) for note in report.result.notes if not note.startswith(_NOT_STARTED)
        ),
        logs=tuple(_readable(*pair) for pair in zip(report.logs, request.bots, strict=True)),
        folder=folder,
    )


def _readable(log: bytes, bot: BotEntry) -> str:
    """Make a log fit to be shown. A single file ran in a folder that the user does not know."""
    text = log.decode("utf-8", errors="replace")
    short = f"{bot.name}{os.sep}" if bot.command[1:] == ("bot.py",) else ""
    for folder in (bot.folder.absolute(), bot.folder.resolve()):
        text = text.replace(f"{folder}{os.sep}", short)
    return printable(text)


def _answers(replay: Replay) -> Iterator[tuple[int, ActionRecord]]:
    """Return every answer, with the step in which the bot was asked."""
    for step in replay.steps:
        for record in step.actions:
            # A step holds the answers that led to it.
            yield step.step - 1, record
    if replay.result is not None and replay.steps:
        for record in replay.result.last_actions or ():
            if replay.steps[-1].requests:
                yield replay.steps[-1].step, record


def _slowest(replay: Replay, players: int) -> tuple[float | None, ...]:
    times: list[list[int]] = [[] for _ in range(players)]
    for _, record in _answers(replay):
        if record.wall_ns:
            times[record.seat].append(record.wall_ns)
    return tuple(max(each) / 1e6 if each else None for each in times)


def _not_started(result: Result) -> Iterator[Failure]:
    notes = [note for note in result.notes if note.startswith(_NOT_STARTED)]
    faults = [fault for fault in result.faults if fault.seat is not None and fault.step is None]
    for fault, note in zip(faults, notes, strict=False):
        seat = fault.seat or 0
        cause = printable(note.removeprefix(f"{_NOT_STARTED}player {seat}: "))
        yield Failure(seat, None, fault.code, cause, "so there was no match")


def _failures(replay: Replay, request: MatchRequest, about: Description) -> Iterator[Failure]:
    counts = _Counts(request.failures)
    ended: set[int] = set()
    for step, record in _answers(replay):
        failed = record.status != "ok"
        count = "" if about.handles_faults else counts.add(record)
        # A bot that has ended fails every later request as well. Once is enough to say it.
        if not failed or record.seat in ended:
            continue
        code = (record.code if record.status == "forfeit" else record.status) or "unknown"
        if code in _ENDED:
            ended.add(record.seat)
        if about.handles_faults:
            effect = "and the rules of the game say what that costs"
        elif record.status == "forfeit":
            effect = "so it forfeited"
            if code in _ENDED or not counts.is_last(record.seat):
                count = ""  # The count is not the reason.
        else:
            effect = "so the default move was played"
        cause = _cause(code, record.reason or "no reason was given", request.clock.per_move_ms)
        yield Failure(record.seat, step, code, cause, f"{effect}{count}")


def _cause(code: str, reason: str, allowance: int) -> str:
    match code:
        case "timeout":
            text = f"no answer within {allowance} ms"
        case "invalid":
            text = f"illegal move: {reason}"
        case "error":
            text = reason
        case "protocol":
            text = f"it wrote something that is not a message: {reason}"
        case "crash":
            text = f"the bot stopped: {reason}"
        case _:
            text = f"{code}: {reason}"
    return printable(text)


@final
class _Counts:
    """Counts the failures of each player, in a game that leaves this to the match loop."""

    def __init__(self, most: int) -> None:
        self._most = most
        self._counts: dict[int, int | None] = {}
        self._late: set[int] = set()

    def is_last(self, seat: int) -> bool:
        """Say whether the player has just reached the number that is a forfeit."""
        return self._counts.get(seat) == self._most

    def add(self, record: ActionRecord) -> str:
        """Count an answer, and say how many failures there are, if that is certain."""
        seat = record.seat
        if record.status == "ok":
            self._late.discard(seat)
            return ""
        late = {record.status, record.code} & {"timeout", "protocol"}
        count = self._counts.get(seat, 0)
        if late and seat in self._late:
            # One slow answer can miss several requests, and counts once. The replay does not say
            # which of them were still waiting for it.
            count = None
        elif count is not None:
            count += 1
        self._counts[seat] = count
        if late:
            self._late.add(seat)
        else:
            self._late.discard(seat)
        return "" if count is None or count > self._most else f" (failure {count} of {self._most})"
