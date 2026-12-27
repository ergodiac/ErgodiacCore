"""The game passes the checks that every game must pass."""

from typing import Any

import pytest

from ergodiac.engine.check import check_game
from ergodiac.games.kaboom import Kaboom


@pytest.mark.parametrize("settings", [{}, {"dealt": 2, "hand_size": 4, "turns_before_call": 0}])
def test_the_game_checker_finds_nothing(settings: dict[str, Any]):
    report = check_game(Kaboom, settings, matches=30)

    assert report.passed, str(report)
