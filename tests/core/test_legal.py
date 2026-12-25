"""Legal actions, and the check of a bot's reply against them."""

import json

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import TypeAdapter, ValidationError

from ergodiac.core.legal import LegalAction, LegalActions, violation

LEGAL = TypeAdapter(LegalActions).validate_json(
    json.dumps(
        [
            {"kind": "draw"},
            {"kind": "bid", "fields": {"amount": {"min": 0, "max": 10, "step": 5}}},
            {"kind": "price", "fields": {"at": {"min": 0, "max": 1.5, "integer": False}}},
            {"kind": "swap", "fields": {"card": {"options": [[0, 1], [2, 5]]}}},
            {"kind": "queue", "fields": {"cards": {"items": [1, 2, 3], "max_items": 2}}},
            {"kind": "bid", "fields": {"all_in": {"options": [True]}}},
            {"kind": "order", "free": True},
        ]
    )
)


@pytest.mark.parametrize(
    "action",
    [
        {"kind": "draw"},
        {"kind": "bid", "amount": 5},
        {"kind": "bid", "all_in": True},
        {"kind": "price", "at": 0.25},
        {"kind": "price", "at": 1},
        {"kind": "swap", "card": [2, 5]},
        {"kind": "queue", "cards": []},
        {"kind": "queue", "cards": [3, 1]},
        {"kind": "order", "anything": {"goes": 1}},
    ],
)
def test_legal_actions_pass(action):
    assert violation(action, LEGAL) is None


@pytest.mark.parametrize(
    ("action", "reason"),
    [
        ({}, "kind is not one of: bid, draw, order, price, queue, swap"),
        ({"kind": "pass"}, "kind is not one of: bid, draw, order, price, queue, swap"),
        ({"kind": ["draw"]}, "kind is not one of: bid, draw, order, price, queue, swap"),
        ({"kind": "draw", "x": 1}, 'draw has no field "x"'),
        ({"kind": "bid"}, "bid needs the field amount"),
        ({"kind": "bid", "amount": 15}, "amount is outside 0 to 10"),
        ({"kind": "bid", "amount": 3}, "amount is not 0 plus a multiple of 5"),
        ({"kind": "bid", "amount": 5.0}, "amount is not an integer"),
        ({"kind": "bid", "amount": True}, "amount is not a number"),
        ({"kind": "bid", "amount": "5"}, "amount is not a number"),
        ({"kind": "price", "at": 1.6}, "at is outside 0 to 1.5"),
        ({"kind": "swap", "card": [5, 2]}, "card is not one of the options"),
        ({"kind": "queue", "cards": 1}, "cards is not a list"),
        ({"kind": "queue", "cards": [1, 1]}, "cards has the same item twice"),
        ({"kind": "queue", "cards": [True]}, "cards has an item that is not one of the options"),
        ({"kind": "queue", "cards": [1, 2, 3]}, "cards does not have 0 to 2 items"),
    ],
)
def test_illegal_actions_are_explained(action, reason):
    assert violation(action, LEGAL) == reason


@pytest.mark.parametrize(
    "rule",
    [
        {"kind": "Bad Name"},
        {"kind": "a", "fields": {"kind": {"options": [1]}}},
        {"kind": "a", "free": True, "fields": {"x": {"options": [1]}}},
        {"kind": "a", "fields": {"x": {"min": 2, "max": 1}}},
        {"kind": "a", "fields": {"x": {"min": 0.5, "max": 1}}},
        {"kind": "a", "fields": {"x": {"min": 0, "max": 1.5, "integer": False, "step": 2}}},
        {"kind": "a", "fields": {"x": {"options": []}}},
        {"kind": "a", "fields": {"x": {"items": [1], "min_items": 3, "max_items": 2}}},
        {"kind": "a", "field": {}},
    ],
)
def test_a_wrong_rule_is_refused(rule):
    with pytest.raises(ValidationError):
        LegalAction.model_validate_json(json.dumps(rule))


def test_a_game_must_list_something():
    with pytest.raises(ValidationError):
        TypeAdapter(LegalActions).validate_json("[]")


json_values = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False) | st.text(max_size=5),
    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=5), inner),
    max_leaves=5,
)


@given(st.dictionaries(st.sampled_from(["kind", "amount", "cards", "x"]), json_values))
def test_any_reply_gets_an_answer(action):
    reason = violation(action, LEGAL)
    assert reason is None or reason


@given(st.integers(), st.integers(0, 50), st.integers(1, 7), st.integers())
def test_the_number_check_agrees_with_listing_every_value(low, width, step, value):
    fields = {"n": {"min": low, "max": low + width, "step": step}}
    rule = LegalAction.model_validate_json(json.dumps({"kind": "a", "fields": fields}))
    near = low + value % (width + 10) - 5
    allowed = near in range(low, low + width + 1, step)
    assert (violation({"kind": "a", "n": near}, [rule]) is None) == allowed
