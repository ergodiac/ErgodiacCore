"""Uses Hypothesis to look for a failing match, and to shorten it."""

import hashlib
import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import final

from ergodiac.core.boundary import GameError
from ergodiac.engine.check.choose import Chooser
from ergodiac.engine.check.table import BrokenError, PlayerError, StuckError

try:
    from hypothesis import HealthCheck, Phase, Verbosity, given, seed, settings
    from hypothesis import strategies as st
    from hypothesis.errors import HypothesisException
except ImportError as error:
    MISSING = 'the game checker needs Hypothesis: pip install "ergodiac-engine[check]"'
    raise ImportError(MISSING, name=error.name) from error

__all__ = ["Result", "search", "shorter", "sweep"]

_CHOICES = 40
# Hypothesis sometimes prefers a number that is written in a loaded module, and so its choices would
# depend on what the program has imported. Nobody writes numbers from here on.
_FAR = 5 * 2**70 + 3
_ALLOWED = (
    HealthCheck.data_too_large,
    HealthCheck.large_base_example,
    HealthCheck.nested_given,
    HealthCheck.too_slow,
)
_MOST_SECONDS = 10.0


class _FailedError(Exception):
    """Tells Hypothesis that a match failed. One place raises it, so there is one bug."""


class _Enough(BaseException):
    """Ends a search. Hypothesis stops at once, because this is not an `Exception`."""


@final
@dataclass(slots=True)
class Result:
    """What a search found.

    Attributes:
        broken: The shortest failure, if there is one.
        counted: How often the rule was tested.
        trouble: Why a match could not be used, for the first one that could not.
    """

    broken: BrokenError | None = None
    counted: int = 0
    trouble: str | None = None


def _size(broken: BrokenError) -> tuple[int, int]:
    replies = broken.steps.replies
    return len(replies), len(str(replies))


def search(
    test: Callable[[Chooser], int],
    *,
    name: str,
    matches: int,
    shorten: int = 150,
    choices: int = _CHOICES,
    seconds: float | None = None,
) -> Result:
    """Try a test on many matches.

    Args:
        test: Plays a match, and returns how often it tested the rule. It raises `BrokenError` if
            the game broke the rule. After a `GameError`, the match does not count.
        name: Decides the random choices, so the same name gives the same matches.
        matches: How many matches to play.
        shorten: How many more matches to play after a failure, to find a shorter one.
        choices: How many choices of a match Hypothesis makes.
        seconds: When to stop. The default is about ten seconds.

    Returns:
        What was found.

    Raises:
        PlayerError: If the player made a mistake. The search stops at once.
    """
    result = Result()
    ends = time.monotonic() + (_MOST_SECONDS if seconds is None else seconds)
    left = shorten
    stopped = False
    mistakes: list[PlayerError] = []

    @seed(int.from_bytes(hashlib.sha256(name.encode()).digest()[:8]))
    @settings(
        max_examples=matches,
        deadline=None,
        database=None,
        derandomize=False,
        phases=(Phase.generate, Phase.shrink),
        report_multiple_bugs=False,
        print_blob=False,
        verbosity=Verbosity.quiet,
        suppress_health_check=_ALLOWED,  # reason: a game may be slow, and may have long matches
    )
    @given(st.data())
    def attempt(data: st.DataObject) -> None:
        nonlocal left, stopped
        stopped = time.monotonic() > ends or (result.broken is not None and left <= 0)
        if stopped:
            raise _Enough
        left -= result.broken is not None

        def draw(n: int) -> int:
            return data.draw(st.integers(_FAR, _FAR + n - 1)) - _FAR

        chooser = Chooser(draw, budget=choices)
        found: BrokenError | None = None
        try:
            counted = test(chooser)
        except BrokenError as broken:
            found = broken
        except (GameError, StuckError) as error:
            result.trouble = result.trouble or str(error)
        except PlayerError as error:
            # Hypothesis would look for a shorter match first.
            mistakes.append(error)
            raise _Enough from error
        else:
            result.counted += 0 if result.broken else counted
        if found is not None:
            if result.broken is None or _size(found) < _size(result.broken):
                result.broken = found
            raise _FailedError

    try:
        attempt()
    except (_FailedError, _Enough):
        pass
    except HypothesisException:
        # Hypothesis may also complain about a search that was stopped, which means nothing. If not,
        # the game did not do the same twice. A failure that was found stands in any case.
        if not stopped:
            result.trouble = result.trouble or "the game did not do the same twice"
    if mistakes:
        raise mistakes[0]
    return result


def sweep(
    test: Callable[[Chooser], int], *, name: str, times: int, seconds: float | None = None
) -> Result:
    """Run a test on matches that have been played, without Hypothesis, up to the first failure.

    Args:
        test: As for `search`.
        name: Decides the random choices.
        times: How often to run it.
        seconds: As for `search`.

    Returns:
        What was found.
    """
    result = Result()
    ends = time.monotonic() + (_MOST_SECONDS if seconds is None else seconds)
    rest = random.Random(name)  # noqa: S311  # reason: only test matches use it, never a real one
    chooser = Chooser(rest.randrange, budget=0)
    for _ in range(times):
        try:
            result.counted += test(chooser)
        except BrokenError as broken:
            result.broken = broken
            break
        except (GameError, StuckError) as error:
            result.trouble = result.trouble or str(error)
        if time.monotonic() > ends:
            break
    return result


def shorter(one: BrokenError, other: BrokenError | None) -> BrokenError:
    """Return the shorter of two failures."""
    return one if other is None or _size(one) <= _size(other) else other
