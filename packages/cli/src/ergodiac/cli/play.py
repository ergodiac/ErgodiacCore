"""Plays a match, and finds out what the author of a bot wants to know about it."""

import itertools
import os
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import final

from ergodiac.cli.find import printable
from ergodiac.cli.hints import hint, split_reports, start_error
from ergodiac.cli.problem import Problem
from ergodiac.cli.seats import NamedBot
from ergodiac.core.boundary import Description
from ergodiac.core.env.game import GameClass
from ergodiac.core.local import connect
from ergodiac.core.replay import ActionRecord, Replay, Result
from ergodiac.core.replay_file import read_replay
from ergodiac.core.seeds import MasterSeed
from ergodiac.engine import BotEntry, MatchRequest, run_match
from ergodiac.engine.supervisor import Launcher
from ergodiac.engine.supervisor.process import MAX_LOG

__all__ = ["REPLAY", "Failure", "Played", "new_folder", "play"]

REPLAY = "replay.jsonl"
_ENDED = {"crash", "limit_exceeded"}
_SILENT = {"timeout", *_ENDED}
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
        effect: What it cost, as a sentence.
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
        answered: Whether each bot has ever answered.
        failures: What went wrong with a bot, in order.
        notes: What else went wrong, such as a mistake in the game.
        logs: What each bot wrote, with short paths for its own files.
        hints: What the author of each bot can do, if that is known.
        folder: Where the replay and the logs are.
    """

    names: tuple[str, ...]
    result: Result
    steps: int
    seconds: float
    slowest_ms: tuple[float | None, ...]
    answered: tuple[bool, ...]
    failures: tuple[Failure, ...]
    notes: tuple[str, ...]
    logs: tuple[str, ...]
    hints: tuple[str | None, ...]
    folder: Path


def new_folder(parent: Path) -> Path:
    """Create the next folder with a number, such as `matches/0001`."""
    try:
        try:
            parent.mkdir(exist_ok=True)
        except FileExistsError as error:
            message = (
                f"{parent} is a file, but the matches go into a folder of that name. Rename it"
            )
            raise Problem(message) from error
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
    game: GameClass, bots: Sequence[NamedBot], folder: Path, seed: MasterSeed, launcher: Launcher
) -> Played:
    """Play one match.

    Args:
        game: The game.
        bots: The bots, in seat order. They get the usual limits of an event.
        folder: An empty folder for the replay and the logs.
        seed: The master seed.
        launcher: Starts the bots.

    Returns:
        What happened.

    Raises:
        Problem: If the match cannot be played.
    """
    request = MatchRequest(bots=tuple(bot.entry for bot in bots))
    host = connect(game)
    file = folder / REPLAY
    began = time.perf_counter()
    try:
        report = run_match(request, host, file, seed=seed, launcher=launcher, author_files=folder)
        replay = read_replay(file)
    except (ValueError, OSError) as error:
        message = f"the match cannot be played: {error}"
        raise Problem(message) from error
    logs = tuple(_readable(*pair) for pair in zip(report.logs, request.bots, strict=True))
    return Played(
        names=tuple(bot.name for bot in request.bots),
        result=report.result,
        steps=report.steps,
        seconds=time.perf_counter() - began,
        slowest_ms=_slowest(replay, len(request.bots)),
        answered=_answered(replay, len(request.bots)),
        failures=(
            *_not_started(report.result, request, logs),
            *_failures(replay, request, host.description),
        ),
        notes=tuple(
            printable(note) for note in report.result.notes if not note.startswith(_NOT_STARTED)
        ),
        logs=logs,
        hints=tuple(hint(log, bot.file) for log, bot in zip(logs, bots, strict=True)),
        folder=folder,
    )


def _readable(log: bytes, bot: BotEntry) -> str:
    """Make a log fit to be shown. A single file ran in a folder that the user does not know."""
    text = split_reports(log.decode("utf-8", errors="replace").replace("\r\n", "\n"))
    short = f"{bot.name}{os.sep}" if bot.command[1:] == ("bot.py",) else ""
    folders = {str(bot.folder.absolute()), str(bot.folder.resolve())}
    # The longer one first: on macOS, /var/x is also a part of its real path, /private/var/x.
    for folder in sorted(folders, key=len, reverse=True):
        path = f"{folder}{os.sep}"
        # Python's report at the time limit has only ASCII, with an escape for every other letter.
        for written in (path, path.encode("ascii", "backslashreplace").decode()):
            text = text.replace(written, short)
    if len(log) >= MAX_LOG:
        text += f"\n(The log was cut off here, after {MAX_LOG:,} bytes.)"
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


def _answered(replay: Replay, players: int) -> tuple[bool, ...]:
    seats = {record.seat for _, record in _answers(replay) if record.code not in _SILENT}
    return tuple(seat in seats for seat in range(players))


def _not_started(result: Result, request: MatchRequest, logs: Sequence[str]) -> Iterator[Failure]:
    notes = [note for note in result.notes if note.startswith(_NOT_STARTED)]
    faults = [fault for fault in result.faults if fault.seat is not None and fault.step is None]
    for fault, note in zip(faults, notes, strict=False):
        seat = fault.seat or 0
        cause = note.removeprefix(f"{_NOT_STARTED}player {seat}: ")
        if fault.code == "timeout":
            cause = f"it was not ready within {request.clock.handshake_ms / 1000:g} seconds"
        elif cause == "it sent error":
            cause = start_error(logs[seat])
        elif cause == "it ended with code 0":
            file = request.bots[seat].command[-1]
            cause = f"it ended at once, without playing. Does {file} end with run(MyBot)?"
        yield Failure(seat, None, fault.code, printable(cause), "There was no match.")


def _failures(replay: Replay, request: MatchRequest, about: Description) -> Iterator[Failure]:
    counts = _Counts(request.failures)
    missed = request.missed_in_a_row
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
            effect = "The rules of the game say what that costs"
        elif record.status == "forfeit":
            effect = "It forfeited"
            if code in _ENDED or not counts.is_last(record.seat):
                count = ""  # The count is not the reason.
                if counts.in_a_row(record.seat) >= missed:
                    effect += f", because it missed {missed} requests in a row"
        else:
            effect = "The default move was played"
        cause = _cause(code, record.reason or "no reason was given", request.clock.per_move_ms)
        yield Failure(record.seat, step, code, cause, f"{effect}{count}.")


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
        self._row: dict[int, int] = {}

    def is_last(self, seat: int) -> bool:
        """Say whether the player has just reached the number that is a forfeit."""
        return self._counts.get(seat) == self._most

    def in_a_row(self, seat: int) -> int:
        """Return how many requests the player has missed since its last answer."""
        return self._row.get(seat, 0)

    def add(self, record: ActionRecord) -> str:
        """Count an answer, and say how many failures there are, if that is certain."""
        seat = record.seat
        if record.status == "ok":
            self._late.discard(seat)
            self._row[seat] = 0
            return ""
        late = {record.status, record.code} & {"timeout", "protocol"}
        self._row[seat] = self.in_a_row(seat) + 1 if late else 0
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
