"""The result of a match."""

import json

import pytest
from pydantic import ValidationError

from ergodiac.core.outcome import Outcome


def parse(**fields):
    return Outcome.model_validate_json(json.dumps({"scores": [3, 1.5], "reason": "done", **fields}))


def test_a_score_for_each_player_is_enough():
    assert parse().ranks is None
    assert parse(ranks=[1, 2], forfeits=[1]).forfeits == (1,)


@pytest.mark.parametrize(
    "fields",
    [
        {"scores": []},
        {"scores": ["3", 1]},
        {"ranks": [1]},
        {"ranks": [1, 2, 3]},
        {"ranks": [1, 3]},
        {"ranks": [0, 1]},
        {"ranks": [2, 2]},
        {"scores": [1, 2, 3], "ranks": [1, 1, 2]},
        {"detail": {"hand": {"$hidden": {"visible_to": [], "value": 1}}}},
        {"detail": {"n": 2**53}},
        {"forfeits": [2]},
        {"forfeits": [1, 0]},
        {"forfeits": [1, 1]},
        {"forfeits": [0, 0, 1]},
        {"reason": "Turn limit"},
        {"rank": [1, 2]},
    ],
)
def test_a_wrong_outcome_is_refused(fields):
    with pytest.raises(ValidationError):
        parse(**fields)


@pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity"])
def test_a_score_is_a_finite_number(number):
    with pytest.raises(ValidationError):
        Outcome.model_validate_json(f'{{"scores": [{number}], "reason": "done"}}')


def test_detail_holds_only_finite_numbers():
    with pytest.raises(ValidationError):
        Outcome.model_validate_json('{"scores": [1], "reason": "done", "detail": {"x": [1e999]}}')


def test_errors_do_not_repeat_the_data():
    with pytest.raises(ValidationError) as error:
        parse(detail="the hidden card")
    assert "hidden card" not in str(error.value)


def test_equal_players_share_a_rank():
    assert parse(scores=[1, 4, 4, 9], ranks=[1, 2, 2, 4]).ranks == (1, 2, 2, 4)
