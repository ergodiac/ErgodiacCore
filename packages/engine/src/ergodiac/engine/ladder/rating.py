"""The rating and the leaderboard: sections 4 and 5 of `specs/ladder/README.md`.

A faster version must give the same numbers, bit for bit, so the order of the sums is part of the
rules.
"""

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import final

from ergodiac.engine.ladder.results import Entry, GameResult, LadderRules, points

__all__ = ["Line", "Rating", "leaderboard", "rate"]

_WIDTH = 1.96  # So many standard errors to each side hold about 95 in 100 cases.


@final
@dataclass(frozen=True, slots=True)
class Rating:
    """The rating of one entry.

    Attributes:
        value: The average number of points.
        low: The lower end of the range that luck allows.
        high: The upper end.
    """

    value: float
    low: float
    high: float


@final
@dataclass(frozen=True, slots=True)
class Line:
    """One line of the leaderboard.

    Attributes:
        place: One more than the number of entries with a higher rating.
        best: The best place that the ranges allow.
        worst: The worst one.
        entry: The entry.
        rating: Its rating.
        games: The number of its results.
        current: The number of those of the current version.
        provisional: Whether there are too few of them to say much.
    """

    place: int
    best: int
    worst: int
    entry: Entry
    rating: Rating
    games: int
    current: int
    provisional: bool


def _add(numbers: Iterable[float]) -> float:
    """Add one number after another. The `sum` of Python corrects rounding, so others differ."""
    total = 0.0
    for number in numbers:
        total += number
    return total


def _average(results: Sequence[tuple[bool, float]], old_games: int) -> float:
    """Return the rating itself (4.6). The sums of the points are exact, in any order.

    Args:
        results: For each result, whether the version is the current one, and the points.
        old_games: See `LadderRules`.
    """
    old = [gain for is_current, gain in results if not is_current]
    new = [gain for is_current, gain in results if is_current]
    if len(old) > old_games:
        return (old_games * _add(old) / len(old) + _add(new)) / (old_games + len(new))
    return (_add(old) + _add(new)) / len(results)


def rate(
    blocks: Sequence[Sequence[tuple[float, float]]], most: float, average: float | None = None
) -> Rating:
    """Rate one entry from its results.

    Args:
        blocks: For each block, the weight and the points of each result, in the order of play.
            No block may be empty, and there must be at least one.
        most: The most points that a game can give.
        average: The rating itself, if it is known without the rounding of the weights.

    Returns:
        The rating.
    """
    weights = [_add(weight for weight, _ in block) for block in blocks]
    earned = [_add(weight * gain for weight, gain in block) for block in blocks]
    weight = _add(weights)
    value = _add(earned) / weight if average is None else average
    if len(blocks) < 2:  # noqa: PLR2004  # reason: one block says nothing about luck
        return Rating(value, 0.0, most)
    squares = 0.0
    for won, share in zip(earned, weights, strict=True):
        away = won - value * share
        squares += away * away
    error = math.sqrt(squares * len(blocks) / (len(blocks) - 1)) / weight
    return Rating(value, max(0.0, value - _WIDTH * error), min(most, value + _WIDTH * error))


def leaderboard(
    entries: Iterable[Entry], games: Iterable[GameResult], rules: LadderRules
) -> tuple[Line, ...]:
    """Rank all entries that have a result.

    Args:
        entries: The entries. Those that are gone get no line.
        games: The games, in the order in which they were played.
        rules: The settings.

    Returns:
        The lines, the best one first.
    """
    present = {entry.name: entry for entry in entries if not entry.gone}
    # For each entry, by block: whether the version is the current one, and the points.
    found: dict[str, dict[int, list[tuple[bool, float]]]] = {name: {} for name in present}
    most = 0.0
    for game in games:
        most = len(game.players) - 1.0
        for seat, gain in points(game).items():
            player = game.players[seat]
            if (entry := present.get(player.entry)) is not None:
                result = (player.version == entry.version, gain)
                found[player.entry].setdefault(game.block, []).append(result)
    rated: list[tuple[Entry, Rating, int, int]] = []
    for name, blocks in found.items():
        if not blocks:
            continue
        results = [result for block in blocks.values() for result in block]
        current = sum(is_current for is_current, _ in results)
        old = len(results) - current
        weight = rules.old_games / old if old > rules.old_games else 1.0
        weighed = [
            [(1.0 if is_current else weight, gain) for is_current, gain in blocks[number]]
            for number in sorted(blocks)
        ]
        rating = rate(weighed, most, _average(results, rules.old_games))
        rated.append((present[name], rating, len(results), current))
    rated.sort(key=lambda one: (-one[1].value, one[0].name))
    return tuple(
        Line(
            place=1 + sum(other.value > rating.value for _, other, _, _ in rated),
            best=1 + sum(other.low > rating.high for _, other, _, _ in rated),
            worst=sum(other.high >= rating.low for _, other, _, _ in rated),
            entry=entry,
            rating=rating,
            games=count,
            current=current,
            provisional=count < rules.provisional,
        )
        for entry, rating, count, current in rated
    )
