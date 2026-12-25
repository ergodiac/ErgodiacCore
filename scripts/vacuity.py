"""Decide whether a Hypothesis property tested enough to mean anything.

A property can pass because its filters threw away nearly every example. Hypothesis has a health
check for this, but where that is switched off, it gives up quietly when under 1% of examples are
valid, and the property passes after one or two. This check fails such a property.
"""

from collections.abc import Mapping, Sequence
from typing import Any

# The dictionary Hypothesis reports for each property. Its format is not a stable interface, so
# tests/repo/test_vacuity.py runs real properties through this module.
type Statistics = Mapping[str, Any]

MIN_SHARE = 0.5
EXHAUSTED = "nothing left to do"


def vacuity(statistics: Statistics, max_examples: int) -> str | None:
    """Judge one property from its statistics.

    Args:
        statistics: What Hypothesis collected while it ran the property.
        max_examples: How many examples the property was allowed.

    Returns:
        Why the property is vacuous, or None. A property with only a few possible inputs is fine if
        Hypothesis tried all of them and at least one was valid.
    """
    phases = ("reuse-phase", "generate-phase")
    cases: Sequence[Mapping[str, Any]] = [
        case for phase in phases for case in statistics.get(phase, {}).get("test-cases", [])
    ]
    valid = sum(case["status"] == "valid" for case in cases)
    needed = 1 if statistics.get("stopped-because") == EXHAUSTED else max_examples * MIN_SHARE
    if valid >= needed:
        return None
    return f"only {valid} of {len(cases)} examples were valid, and at least {needed:g} are needed"
