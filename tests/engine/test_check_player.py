"""The game checker with a player that the caller gives."""

import pickle
import random
from collections.abc import Iterator
from functools import partial
from typing import Any, cast

import pytest
from late_games import (
    CarelessCamp,
    FreeCamp,
    LateLeak,
    LateRule,
    LateSlips,
    Ridge,
    climber,
)
from take_stones import TakeStones

from ergodiac.core.boundary import Request
from ergodiac.engine.check import PlayerError, Report, check_game

# These find each mistake with room to spare, and stay quick.
check = partial(check_game, matches=15, shorten=0)


@pytest.fixture(scope="module", autouse=True)
def _no_time_limit() -> Iterator[None]:
    """Let each check play all its matches, however slow or busy the computer is."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("ergodiac.engine.check.search._MOST_SECONDS", 3600.0)
        yield


@pytest.fixture
def here(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start no new processes, which take most of the time of a small check."""
    monkeypatch.setattr("ergodiac.engine.check.process._HASH_SEEDS", ())


def codes(report: Report) -> set[str]:
    return {finding.code for finding in report.findings}


@pytest.mark.parametrize("game", [LateRule, LateLeak, LateSlips])
def test_a_late_mistake_is_missed_without_a_player(game: type[Ridge]):
    report = check(game, matches=25)
    assert report.passed, str(report)


@pytest.mark.usefixtures("here")
def test_a_player_finds_a_late_wrong_rule():
    report = check(LateRule, player=climber, matches=25)
    assert codes(report) <= {"answers", "legal"}, str(report)
    finding = report.findings[0]
    assert "there is no third tent" in finding.message
    assert finding.steps is not None
    assert len(finding.steps.replies) > 20


@pytest.mark.usefixtures("here")
def test_the_same_call_gives_the_same_report():
    first, second = (check(LateRule, player=climber, matches=5) for _ in range(2))
    assert first == second


@pytest.mark.usefixtures("here")
def test_a_player_finds_a_late_leak():
    report = check(LateLeak, player=climber)
    assert codes(report) == {"secrets"}, str(report)
    (finding,) = report.findings
    assert finding.steps is not None
    assert len(finding.steps.replies) >= 20
    assert "change the shuffle in the stream 'deck'" in finding.steps.note


def test_the_other_checks_use_the_player_as_well():
    report = check(LateSlips, player=climber)
    assert codes(report) == {"repeatable", "forfeits"}, str(report)
    assert "new Python process" in report.findings[0].message
    assert "the tent is empty" in report.findings[1].message


def test_a_correct_game_passes_with_a_player():
    # No new process could import this function. That is fine, as only its moves go there.
    def vandal(request: Request) -> dict[str, object]:
        action = climber(request)
        request.observation.clear()  # It has a copy, so the match stays as it is.
        return action

    report = check(Ridge, player=vandal)
    assert report.passed, str(report)
    assert "repeatable" not in report.not_tested


@pytest.mark.usefixtures("here")
def test_a_late_free_rule_is_tested():
    report = check(FreeCamp, player=climber, matches=25)
    assert report.passed, str(report)
    assert report.counted["refuse"] > 50


@pytest.mark.usefixtures("here")
def test_a_mistake_in_a_late_free_rule_is_found():
    assert "refuse" in codes(check(CarelessCamp, player=climber))


def failing(request: Request) -> dict[str, object]:
    if request.observation["turn"] == 21:
        message = "no idea"
        raise LookupError(message)
    return climber(request)


@pytest.mark.usefixtures("here")
def test_a_failing_player_is_not_a_mistake_of_the_game():
    with pytest.raises(PlayerError) as caught:
        check(Ridge, player=failing)
    message = str(caught.value)
    assert "the player is wrong, not the game: LookupError: no idea" in message
    assert "phase 'climb'" in message
    assert '"turn": 21' in message
    assert isinstance(caught.value.__cause__, LookupError)
    # The request repeats the mistake, also after a trip to another process.
    request = pickle.loads(pickle.dumps(caught.value)).request  # noqa: S301  # reason: made in this line
    with pytest.raises(LookupError):
        failing(request)


@pytest.mark.usefixtures("here")
@pytest.mark.parametrize(
    ("answer", "words"),
    [
        ({"kind": "climb", "path": 1000}, "is not legal: "),
        ({"kind": "jump"}, "is not legal: kind is not one of: climb"),
        ({"path": 1}, "is not legal: "),
        ({"kind": "climb", "path": {1, 2}}, "the action"),
        (None, "it must return an action"),
        ("climb", "it must return an action"),
    ],
)
def test_a_wrong_answer_is_a_mistake_of_the_player(answer: Any, words: str):
    with pytest.raises(PlayerError, match="the player is wrong, not the game") as caught:
        check(Ridge, player=lambda _: answer)
    assert words in str(caught.value)


@pytest.mark.usefixtures("here")
def test_a_mistake_that_only_odd_moves_show_is_one_of_the_player():
    def sure(request: Request) -> dict[str, object]:
        # The player leaves a multiple of four if it can, and thinks that it always can.
        return {"kind": "take", "count": cast("int", request.observation["stones"]) % 4}

    with pytest.raises(PlayerError, match="is not legal: count"):
        check(TakeStones, player=sure)


@pytest.mark.usefixtures("here")
def test_a_player_must_give_the_same_answer_again():
    rng = random.Random(1)  # noqa: S311  # reason: seeded generator for test data

    def moody(request: Request) -> dict[str, object]:
        most = min(3, cast("int", request.observation["stones"]))
        return {"kind": "take", "count": rng.randint(1, most)}

    with pytest.raises(PlayerError, match="two different actions for the same request"):
        check(TakeStones, player=moody)
