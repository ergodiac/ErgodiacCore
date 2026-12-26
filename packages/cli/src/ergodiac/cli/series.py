"""Plays several matches between the same bots, and counts who won."""

import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import final

from ergodiac.cli.find import printable
from ergodiac.cli.play import Played, play
from ergodiac.cli.problem import Problem
from ergodiac.cli.seats import NamedBot
from ergodiac.cli.shell import command
from ergodiac.cli.summary import places, show_failures
from ergodiac.core.boundary import Description
from ergodiac.core.env.game import GameClass
from ergodiac.core.seeds import MasterSeed
from ergodiac.engine.supervisor import Launcher

__all__ = ["Series", "as_data", "play_series", "show_series", "why"]


@final
@dataclass(frozen=True, slots=True)
class SeriesMatch:
    """One match of several.

    Attributes:
        seats: The bot in each seat, as its number in the order that the user gave.
        seed: The seed that repeats the match.
        played: What happened.
    """

    seats: tuple[int, ...]
    seed: str
    played: Played


@final
@dataclass(frozen=True, slots=True)
class Series:
    """The matches that were played.

    Attributes:
        game: What the user typed for the game.
        bots: The bots, in the order that the user gave.
        asked: How many matches there should be.
        matches: Those that were played. The last one may have no result.
        stopped: Why there are no more, if the user or a mistake stopped them.
    """

    game: str
    bots: tuple[NamedBot, ...]
    asked: int
    matches: tuple[SeriesMatch, ...]
    stopped: Problem | KeyboardInterrupt | None = None

    @property
    def names(self) -> list[str]:
        """The names of the bots, with a number for those that share one."""
        names = [printable(bot.entry.name) for bot in self.bots]
        return [
            f"{name} ({names[:i].count(name) + 1})" if names.count(name) > 1 else name
            for i, name in enumerate(names)
        ]

    def again(self, match: SeriesMatch) -> str:
        """Return the command that repeats a match. The order of the bots counts as well."""
        bots = [self.bots[bot].text for bot in match.seats]
        return command("match", self.game, *bots, "--seed", match.seed)


@final
@dataclass(slots=True)
class _Record:
    """What one bot has reached in all the matches with a result."""

    won: int = 0
    drew: int = 0
    lost: int = 0
    total: float = 0
    matches: int = 0

    @property
    def average(self) -> float:
        """The average score."""
        return self.total / self.matches if self.matches else 0


def play_series(
    game: GameClass,
    bots: Sequence[NamedBot],
    seed: str,
    count: int,
    folder: Path,
    *,
    launcher: Launcher,
    typed: str,
) -> Series:
    """Play matches one after another. In each one, the bots move on by one seat.

    The bots play with the same seed until each has had every seat, so that no bot gets the better
    cards. The next matches have the next seed. A match without a result is the last one, because
    the others would probably fail in the same way. If the command is stopped, the matches that are
    over still count.

    Args:
        game: The game.
        bots: The bots.
        seed: The first seed, as hexadecimal digits.
        count: How many matches to play.
        folder: An empty folder. One match uses it, and several get a folder inside it for each.
        launcher: Starts the bots.
        typed: What the user typed for the game.

    Returns:
        The matches.

    Raises:
        Problem: If not even one match could be played.
        KeyboardInterrupt: If the command was stopped before the end of the first match.
    """
    start = int(seed, 16)
    matches: list[SeriesMatch] = []
    stopped: Problem | KeyboardInterrupt | None = None
    try:
        for i in range(count):
            first = i % len(bots)
            seats = tuple((first + seat) % len(bots) for seat in range(len(bots)))
            number = (start + i // len(bots)) % (1 << 256)
            place = folder if count == 1 else _inside(folder, i + 1)
            master = MasterSeed(f"{number:064x}")
            played = play(game, [bots[bot] for bot in seats], place, master, launcher)
            matches.append(SeriesMatch(seats, f"{number:x}", played))
            _show_progress(f"{i + 1} of {count}" if count > 1 else "")
            if played.result.outcome is None:
                break
    except (Problem, KeyboardInterrupt) as error:
        if not matches:
            raise
        stopped = error
    _show_progress("")
    return Series(typed, tuple(bots), count, tuple(matches), stopped)


def _inside(folder: Path, number: int) -> Path:
    place = folder / f"{number:04}"
    try:
        place.mkdir()
    except OSError as error:
        message = f"the folder {place} cannot be created: {error.strerror or error}"
        raise Problem(message) from error
    return place


def _show_progress(text: str) -> None:
    """Write over the last line of a terminal."""
    if sys.stderr.isatty():
        print(f"\r{text:20}\r{text}", end="", file=sys.stderr, flush=True)


def _records(series: Series, about: Description) -> list[_Record]:
    records = [_Record() for _ in series.bots]
    for match in series.matches:
        outcome = match.played.result.outcome
        if outcome is None:
            continue
        ranks = places(outcome, higher_wins=about.higher_score_wins)
        for seat, bot in enumerate(match.seats):
            record = records[bot]
            record.matches += 1
            record.total += outcome.scores[seat]
            if ranks[seat] > 1:
                record.lost += 1
            elif ranks.count(1) > 1:
                record.drew += 1
            else:
                record.won += 1
    return records


def show_series(series: Series, about: Description) -> None:
    """Print how often each bot won, and what went wrong first with each."""
    records = _records(series, about)
    seconds = sum(match.played.seconds for match in series.matches)
    counted = records[0].matches
    matches = f"{counted} matches" if counted else "no match with a result"
    print(f"{about.name}: {matches}, {seconds:.1f} s")
    if counted:
        _show_records(series, records)
    failed = [_show_failures_of(series, bot) for bot in range(len(series.bots))]
    if counted and not any(failed):
        print("Failures: none")
    last = series.matches[-1].played
    if last.result.outcome is None:
        print(
            f"Match {len(series.matches)} of {series.asked} had no result, so it was the last one"
        )
        for note in last.notes:
            print(f"  {note}")
    if series.stopped is not None:
        print(f"Stopped after {len(series.matches)} of {series.asked} matches")


def _show_records(series: Series, records: Sequence[_Record]) -> None:
    counted = records[0].matches
    width = max(map(len, series.names))
    digits = len(str(counted))
    for name, record in zip(series.names, records, strict=True):
        counts = (
            f"won {record.won:{digits}}  drew {record.drew:{digits}}  lost {record.lost:{digits}}"
        )
        print(f"  {name:{width}}  {counts}  average score {record.average:.4g}")
    if counted % len(records):
        print(f"The seats are uneven, because {counted} is not a multiple of {len(records)}")


def _show_failures_of(series: Series, bot: int) -> bool:
    """Count the failures of a bot, and explain those of the first match that has any."""
    counts: Counter[str] = Counter()
    first: SeriesMatch | None = None
    for match in series.matches:
        seat = match.seats.index(bot)
        codes = [failure.code for failure in match.played.failures if failure.seat == seat]
        if codes and first is None:
            first = match
        counts.update(codes)
    if first is None:
        return False
    kinds = ", ".join(f"{count} {code}" for code, count in counts.most_common())
    print(f"\nFailures of {series.names[bot]}: {kinds}")
    print(f"The first are in {first.played.folder}. To play that match again:")
    print(f"  {printable(series.again(first), whole=True)}")
    show_failures(first.played, first.seats.index(bot))
    return True


def why(stopped: BaseException) -> str:
    """Say in a word why there is no complete result."""
    return "stopped" if isinstance(stopped, KeyboardInterrupt) else str(stopped)


def as_data(series: Series, about: Description) -> dict[str, object]:
    """Return the matches as plain data. The format may still change."""
    records = _records(series, about)
    return {
        "format": "ergodiac.match",
        "format_version": 0,
        "game": about.name,
        "asked": series.asked,
        "error": None if series.stopped is None else why(series.stopped),
        "bots": [
            {
                "name": bot.entry.name,
                "won": record.won,
                "drew": record.drew,
                "lost": record.lost,
                "average_score": record.average,
            }
            for bot, record in zip(series.bots, records, strict=True)
        ],
        "matches": [_match_data(match) for match in series.matches],
    }


def _match_data(match: SeriesMatch) -> dict[str, object]:
    played, outcome = match.played, match.played.result.outcome
    return {
        "folder": str(played.folder),
        "seed": match.seed,
        "bots": match.seats,
        "status": played.result.status,
        "outcome": None if outcome is None else outcome.model_dump(mode="json"),
        "steps": played.steps,
        "seconds": round(played.seconds, 3),
        "slowest_ms": played.slowest_ms,
        "failures": [asdict(failure) for failure in played.failures],
        "notes": played.result.notes,
    }
