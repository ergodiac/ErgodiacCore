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
        {"ranks": [1, 3]},
        {"ranks": [0, 1]},
        {"forfeits": [2]},
        {"forfeits": [1, 0]},
        {"forfeits": [1, 1]},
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
