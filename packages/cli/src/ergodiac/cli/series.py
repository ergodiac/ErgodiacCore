"""Plays several matches between the same bots, and counts who won."""

import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import final

from ergodiac.cli.find import printable
from ergodiac.cli.play import Played, play
from ergodiac.cli.summary import places, show_failures
from ergodiac.core.boundary import Description
from ergodiac.core.env.game import GameClass
from ergodiac.core.seeds import MasterSeed
from ergodiac.engine import BotEntry

__all__ = ["Series", "as_data", "play_series", "show_series"]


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
        names: The bots, in the order that the user gave.
        asked: How many matches there should be.
        matches: Those that were played. The last one may have no result.
    """

    names: tuple[str, ...]
    asked: int
    matches: tuple[SeriesMatch, ...]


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
    game: GameClass, bots: Sequence[BotEntry], seed: str, count: int, folder: Path
) -> Series:
    """Play matches one after another. In each one, the bots move on by one seat.

    The bots play with the same seed until each has had every seat, so that no bot gets the better
    cards. The next matches have the next seed. A match without a result is the last one, because
    the others would probably fail in the same way.

    Args:
        game: The game.
        bots: The bots.
        seed: The first seed, as hexadecimal digits.
        count: How many matches to play.
        folder: An empty folder. One match uses it, and several get a folder inside it for each.

    Returns:
        The matches.
    """
    start = int(seed, 16)
    matches: list[SeriesMatch] = []
    for i in range(count):
        first = i % len(bots)
        seats = tuple((first + seat) % len(bots) for seat in range(len(bots)))
        number = (start + i // len(bots)) % (1 << 256)
        place = folder
        if count > 1:
            place = folder / f"{i + 1:04}"
            place.mkdir()
        played = play(game, [bots[bot] for bot in seats], place, MasterSeed(f"{number:064x}"))
        matches.append(SeriesMatch(seats, f"{number:x}", played))
        if count > 1 and sys.stderr.isatty():
            print(f"\r{i + 1} of {count} ", end="", file=sys.stderr, flush=True)
        if played.result.outcome is None:
            break
    if count > 1 and sys.stderr.isatty():
        print("\r", end="", file=sys.stderr)
    return Series(tuple(bot.name for bot in bots), count, tuple(matches))


def _records(series: Series, about: Description) -> list[_Record]:
    records = [_Record() for _ in series.names]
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
    print(f"{about.name}: {records[0].matches} matches, {seconds:.1f} s")
    width = max(map(len, series.names))
    digits = len(str(records[0].matches))
    for name, record in zip(series.names, records, strict=True):
        counts = (
            f"won {record.won:{digits}}  drew {record.drew:{digits}}  lost {record.lost:{digits}}"
        )
        print(f"  {printable(name):{width}}  {counts}  average score {record.average:.4g}")
    failed = False
    for bot in range(len(series.names)):
        failed |= _show_failures_of(series, bot)
    if not failed:
        print("Failures: none")
    last = series.matches[-1].played
    if last.result.outcome is None:
        print(
            f"Match {len(series.matches)} of {series.asked} had no result, so it was the last one"
        )
        for note in last.notes:
            print(f"  {note}")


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
    print(f"\nFailures of {printable(series.names[bot])}: {kinds}")
    print(f"The first are in {first.played.folder}, seed {first.seed}:")
    show_failures(first.played, first.seats.index(bot))
    return True


def as_data(series: Series, about: Description) -> dict[str, object]:
    """Return the matches as plain data. The format may still change."""
    records = _records(series, about)
    return {
        "format": "ergodiac.match",
        "format_version": 0,
        "game": about.name,
        "bots": [
            {
                "name": name,
                "won": record.won,
                "drew": record.drew,
                "lost": record.lost,
                "average_score": record.average,
            }
            for name, record in zip(series.names, records, strict=True)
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
