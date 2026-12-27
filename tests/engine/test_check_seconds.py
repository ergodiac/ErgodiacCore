"""The time limit of the game checker, and what the report says about a long run."""

from functools import partial
from itertools import count
from types import SimpleNamespace
from typing import Any

import pytest
from late_games import Ridge, climber
from take_stones import TakeStones

from ergodiac.engine.check import check_game, run

check = partial(check_game, player=climber, matches=6, shorten=0)


@pytest.fixture(autouse=True)
def _quick(monkeypatch: pytest.MonkeyPatch) -> None:
    """Set no limit by the speed of the computer, and start no new processes, which are slow."""
    monkeypatch.setattr("ergodiac.engine.check.search._MOST_SECONDS", 3600.0)
    monkeypatch.setattr("ergodiac.engine.check.process._HASH_SEEDS", ())


def test_the_report_names_the_phases_that_were_reached():
    report = check(Ridge)
    assert report.phases.keys() == {"climb", "camp"}
    assert f"climb {report.phases['climb']}, camp {report.phases['camp']}." in str(report)
    report = check(Ridge, player=None, seconds=3600)
    assert report.phases.keys() == {"climb"}
    report = check(Ridge, player=None)
    assert not report.phases
    assert "Phases" not in str(report)


def test_the_time_for_each_check_can_be_chosen(monkeypatch: pytest.MonkeyPatch):
    def matches(seconds: float | None) -> int:
        # A clock that goes on by a second whenever somebody looks.
        clock = SimpleNamespace(monotonic=partial(next, count()))
        monkeypatch.setattr("ergodiac.engine.check.search.time", clock)
        return check_game(TakeStones, {"stones": 5}, seconds=seconds, matches=30).counted["answers"]

    monkeypatch.setattr("ergodiac.engine.check.search._MOST_SECONDS", 10.0)
    assert matches(None) == matches(10) <= 10
    assert 10 < matches(20) <= 20
    assert matches(1000) == 30


def test_a_long_run_keeps_only_the_first_matches(monkeypatch: pytest.MonkeyPatch):
    new: list[int] = []
    play_on = run._play_on

    def noted(*args: Any) -> None:
        new[-1] += 1
        play_on(*args)

    def counted() -> dict[str, int]:
        new.append(0)
        report = check(Ridge, seconds=3600)
        assert report.passed, str(report)
        return {code: report.counted[code] for code in ("repeatable", "questions", "separate")}

    monkeypatch.setattr(run, "_play_on", noted)
    usual = counted()
    monkeypatch.setattr(run, "_MOST_KEPT", 1)
    # The checks that play a match again get new ones in place of those that were not kept.
    assert counted() == usual
    assert new[0] == run._REHEARSALS
    assert new[1] > new[0] + usual["repeatable"]


@pytest.mark.parametrize("seconds", [0, -1, float("nan"), float("inf"), 86_401])
def test_a_wrong_time_is_refused(seconds: float):
    with pytest.raises(ValueError, match="seconds must be more than 0"):
        check_game(TakeStones, seconds=seconds)
