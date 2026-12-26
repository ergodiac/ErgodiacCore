"""What `ergodiac match` prints about a match."""

import math
import re

from ergodiac.cli.find import printable
from ergodiac.cli.play import Played
from ergodiac.core.boundary import Description
from ergodiac.core.outcome import Outcome

__all__ = ["places", "show_failures", "show_log", "show_match", "words"]

_MOST_FAILURES = 10
_LOG_LINES = 15
# How the SDK, and Python when the time is up, start a report about the bot's own code.
_REPORTS = ("Your code failed", "Timeout (")
_SDK_LINE = re.compile(r'\s*File ".*ergodiac[/\\]sdk[/\\]\w+\.py", line ')


def show_match(played: Played, about: Description, *, whole_logs: bool) -> None:
    """Print the scores and what went wrong.

    Args:
        played: The match.
        about: The game.
        whole_logs: Whether to print all that the bots wrote, and not only what explains a failure.
    """
    outcome = played.result.outcome
    ending = "no result" if outcome is None else outcome.reason
    print(f"{about.name}: {played.steps} steps, {played.seconds:.1f} s, {ending}")
    if outcome is not None:
        _show_scores(played, outcome, about)
    if played.result.stopped is not None:
        print(f"The match was stopped early: {played.result.stopped}")
    for note in played.notes:
        print(note)
    for seat in range(len(played.names)):
        show_failures(played, seat, with_log=not whole_logs)
        if whole_logs:
            show_log(played, seat)


def _show_scores(played: Played, outcome: Outcome, about: Description) -> None:
    results = words(outcome, higher_wins=about.higher_score_wins)
    scores = [f"{score:.10g}" for score in outcome.scores]
    widths = [max(map(len, texts)) for texts in (played.names, scores, results)]
    for seat, slowest in enumerate(played.slowest_ms):
        texts = (played.names[seat], scores[seat], results[seat])
        name, score, result = (f"{text:{n}}" for text, n in zip(texts, widths, strict=True))
        time = "never asked" if slowest is None else f"slowest move {math.ceil(slowest)} ms"
        print(f"  player {seat}  {printable(name)}  score {score}  {result}  {time}")


def places(outcome: Outcome, *, higher_wins: bool) -> list[int]:
    """Return the place of each player, from 1. Equal players share one."""
    if outcome.ranks is not None:
        return list(outcome.ranks)
    sign = -1 if higher_wins else 1
    order = [sign * score for score in outcome.scores]
    return [1 + sum(other < own for other in order) for own in order]


def words(outcome: Outcome, *, higher_wins: bool) -> list[str]:
    """Say in a word how each player did."""
    ranks = places(outcome, higher_wins=higher_wins)
    results: list[str] = []
    for seat, rank in enumerate(ranks):
        if len(set(ranks)) == 1:
            result = "draw" if len(ranks) > 1 else "finished"
        elif rank == 1:
            result = "won" if ranks.count(1) == 1 else "shared first place"
        else:
            result = "lost" if len(ranks) == 2 else f"place {rank}"  # noqa: PLR2004  # reason: only a match of two has one loser
        results.append(f"{result}, forfeit" if seat in outcome.forfeits else result)
    return results


def show_log(played: Played, seat: int) -> None:
    """Print all that a bot wrote."""
    log = played.logs[seat]
    who = f"player {seat} ({printable(played.names[seat])})"
    print(f"The log of {who}:\n{log.rstrip()}\n" if log.strip() else f"The log of {who} is empty.")


def show_failures(played: Played, seat: int, *, with_log: bool = True) -> None:
    """Explain what went wrong with one bot, with the part of its log that helps most."""
    failures = [failure for failure in played.failures if failure.seat == seat]
    if not failures:
        return
    who = f"player {seat} ({printable(played.names[seat])})"
    print()
    for failure in failures[:_MOST_FAILURES]:
        if failure.step is None:
            print(f"{who} did not start: {failure.cause}, {failure.effect}")
        else:
            print(f"{who}, step {failure.step}: {failure.cause}, {failure.effect}")
    if len(failures) > _MOST_FAILURES:
        print(f"{who} failed {len(failures) - _MOST_FAILURES} more times")
    if not with_log:
        return
    print("From its log:" if played.logs[seat].strip() else "Its log is empty.")
    for line in _excerpt(played.logs[seat]):
        print(f"  {line}")
    print()


def _excerpt(log: str) -> list[str]:
    """Take the first report of the SDK from a log, or else the end of it."""
    # The report of Python at the time limit also has the lines of the SDK.
    lines = [line for line in log.splitlines() if not _SDK_LINE.match(line)]
    reports = [i for i, line in enumerate(lines) if line.startswith(_REPORTS)]
    if not reports:
        return lines[-_LOG_LINES:]
    end = reports[1] if len(reports) > 1 else len(lines)
    return lines[reports[0] : end][:_LOG_LINES]
