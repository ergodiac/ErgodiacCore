"""Hypothesis profiles, and the check that every property tested something."""

import os
from typing import TYPE_CHECKING, Any, cast

import pytest
from hypothesis import settings
from hypothesis.statistics import collector

from vacuity import Statistics, vacuity

if TYPE_CHECKING:
    from collections.abc import Callable

settings.register_profile("dev", max_examples=50, print_blob=True)
settings.register_profile("ci", max_examples=200, derandomize=True, print_blob=True)
settings.register_profile("thorough", max_examples=2000, print_blob=True)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "dev"))


@pytest.hookimpl(wrapper=True, trylast=True)
def pytest_runtest_call(item: pytest.Item):
    """Fail a property that passed while testing almost nothing."""
    outer: Callable[[Statistics], None] | None = collector.value
    collected: list[Statistics] = []

    def note(statistics: Statistics) -> None:
        collected.append(statistics)
        if outer is not None:
            outer(statistics)

    # Hypothesis types this variable by its default, which is None.
    with cast("Any", collector).with_value(note):
        result = yield
    test = getattr(item, "obj", None)
    limits: settings = getattr(test, "_hypothesis_internal_use_settings", settings())
    for statistics in collected:
        if problem := vacuity(statistics, limits.max_examples):
            pytest.fail(f"vacuous property: {problem}", pytrace=False)
    return result
