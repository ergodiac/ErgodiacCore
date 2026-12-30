"""Legal actions, and the check of a bot's reply against them."""

import json
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import JsonValue, TypeAdapter, ValidationError

from ergodiac.core.legal import (
    Items,
    LegalAction,
    LegalActions,
    ListOf,
    Number,
    Option,
    Violation,
    violation,
)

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
        ({"kind": "bid", "all_in": 1}, "all_in is not one of the options"),
        ({"kind": "draw", "\ud800\u202e": 1}, r'draw has no field "\ud800\u202e"'),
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
    found = violation(action, LEGAL)
    assert found is not None
    assert found.reason == reason


def test_a_violation_never_repeats_raw_text_from_the_bot():
    found = violation({"kind": "draw", "\ud800\x9b": 1}, LEGAL)
    assert found == Violation("unknown_field", None, r'draw has no field "\ud800\u009b"')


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
        {"kind": "a", "fields": {"Bad\n": {"options": [1]}}},
        {"kind": "a", "fields": {"x": {"items": [1], "min_items": 2, "max_items": 2}}},
        {"kind": "a", "fields": {"x": {"items": [], "min_items": 1, "max_items": 2}}},
        {"kind": "a", "fields": {"x": {"items": [5, 5, 7], "max_items": 2}}},
    ],
)
def test_a_wrong_rule_is_refused(rule):
    with pytest.raises(ValidationError):
        LegalAction.model_validate_json(json.dumps(rule))


def test_a_game_must_list_something():
    with pytest.raises(ValidationError):
        TypeAdapter(LegalActions).validate_json("[]")


# Characters that are awkward to print or encode, including half of a surrogate pair.
texts = st.text('ab"\\\n\x9b\u202e\ud800\U0001f0a1', max_size=5)
json_values = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False) | texts,
    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(texts, inner, max_size=3),
    max_leaves=5,
)
names = st.sampled_from(["kind", "amount", "cards", "x"]) | texts


@given(st.dictionaries(names, json_values, max_size=4))
def test_any_reply_gets_an_answer(action):
    found = violation(action, LEGAL)
    if found is not None:
        assert found.reason.isascii()
        assert found.reason.isprintable()


@given(st.integers(), st.integers(0, 50), st.integers(1, 7), st.integers())
def test_the_number_check_agrees_with_listing_every_value(low, width, step, value):
    fields = {"n": {"min": low, "max": low + width, "step": step}}
    rule = LegalAction.model_validate_json(json.dumps({"kind": "a", "fields": fields}))
    near = low + value % (width + 10) - 5
    allowed = near in range(low, low + width + 1, step)
    assert (violation({"kind": "a", "n": near}, [rule]) is None) == allowed


def one(field):
    return [LegalAction.model_validate_json(json.dumps({"kind": "a", "fields": {"x": field}}))]


@pytest.mark.parametrize(
    ("option", "reply", "legal"),
    [
        (1.0, 1, True),
        (1, 1.0, True),
        (1, True, False),
        ([1], [True], False),
        ([1, 2], [1], False),
        ({"a": 1}, {}, False),
        ({"a": 1}, 1, False),
        ({"a": 1}, {"a": 1.0}, True),
        ({"a": 1}, {"a": True}, False),
        ({"a": 1}, {"a": 1, "b": 2}, False),
    ],
)
def test_options_compare_as_json_values(option, reply, legal):
    assert (violation({"kind": "a", "x": reply}, one({"options": [option]})) is None) == legal


def test_the_first_wrong_name_is_given_and_cut_to_32_characters():
    rule = LegalAction.model_validate_json(
        '{"kind": "a", "fields": {"y": {"options": [1]}, "x": {"options": [1]}}}'
    )
    found = violation({"kind": "a"}, [rule])
    assert found == Violation("missing_field", "x", "a needs the field x")
    found = violation({"kind": "draw", "c" * 40: 1, "b" * 40: 1}, LEGAL)
    assert found == Violation("unknown_field", None, f'draw has no field "{"b" * 32}"')


def test_the_rule_with_the_most_similar_fields_explains_the_problem():
    number = {"min": 0, "max": 5}
    rules = TypeAdapter(LegalActions).validate_json(
        json.dumps([{"kind": "a"}, {"kind": "a", "fields": dict.fromkeys("xyz", number)}])
    )
    found = violation({"kind": "a", "x": 1, "y": 1}, rules)
    assert found == Violation("missing_field", "z", "a needs the field z")


def test_a_player_with_no_cards_can_send_an_empty_list():
    rule = one({"items": [], "max_items": 0})
    assert violation({"kind": "a", "x": []}, rule) is None
    assert violation({"kind": "a", "x": [1]}, rule) is not None


@pytest.mark.parametrize("number", ["NaN", "1e999"])
def test_options_hold_only_finite_numbers(number):
    with pytest.raises(ValidationError):
        LegalAction.model_validate_json(
            f'{{"kind": "a", "fields": {{"x": {{"options": [{number}]}}}}}}'
        )


def test_a_huge_reply_is_not_read_again_for_every_rule():
    class Counted(list):
        reads = 0

        def __iter__(self):
            Counted.reads += 1
            return super().__iter__()

    huge = Counted([0] * 1000)
    assert violation({"kind": "a", "x": huge}, one({"options": [[1, 2]]}) * 300) is not None
    assert Counted.reads == 0


ORDERS = {
    "max_items": 5,
    "each": {
        "side": {"options": ["buy", "sell"]},
        "quantity": {"min": 1, "max": 10},
        "limit": {"min": -10_000, "max": 10_000, "integer": False, "places": 2},
    },
}
ORDER = {"side": "buy", "quantity": 3, "limit": 41.25}


def problem(orders, rule=ORDERS):
    found = violation(
        {"kind": "trade", "orders": orders},
        [
            LegalAction.model_validate_json(
                json.dumps({"kind": "trade", "fields": {"orders": rule}})
            )
        ],
    )
    if found is None:
        return None
    assert (found.code, found.field) == ("bad_value", "orders")
    return found.reason


@pytest.mark.parametrize(
    "orders", [[], [ORDER], [ORDER] * 5, [{**ORDER, "limit": 41}], [{**ORDER, "limit": 41.0}]]
)
def test_a_list_of_objects_is_accepted(orders):
    assert problem(orders) is None


@pytest.mark.parametrize(
    ("orders", "reason"),
    [
        ({}, "orders is not a list"),
        ([ORDER] * 6, "orders does not have 0 to 5 items"),
        ([ORDER, 1], "orders item 2 is not an object"),
        ([[ORDER]], "orders item 1 is not an object"),
        ([{"side": "buy", "limit": 1}], "orders item 1 needs the field quantity"),
        ([ORDER, {**ORDER, "\x9bnote": 1}], r'orders item 2 has no field "\u009bnote"'),
        ([{**ORDER, "limit": 41.255}], "orders item 1: limit has more than 2 decimals"),
        ([{**ORDER, "limit": 10_000.01}], "orders item 1: limit is outside -10000 to 10000"),
        ([{**ORDER, "limit": "1"}], "orders item 1: limit is not a number"),
        ([ORDER, {**ORDER, "quantity": 0}], "orders item 2: quantity is outside 1 to 10"),
        ([{**ORDER, "quantity": 3.0}], "orders item 1: quantity is not an integer"),
        ([{**ORDER, "side": ["buy"]}], "orders item 1: side is not one of the options"),
    ],
)
def test_a_refusal_names_the_item(orders, reason):
    assert problem(orders) == reason


def test_every_price_in_cents_is_accepted():
    rule = Number(min=-10_000, max=10_000, integer=False, places=2)
    assert all(rule.problem(cents / 100) is None for cents in range(-1_000_000, 1_000_001))
    # As text, a price takes the same way as in a message.
    assert all(rule.problem(json.loads(f"{n // 100}.{n % 100:02}")) is None for n in range(10**5))


@pytest.mark.parametrize("places", range(1, 16))
def test_the_largest_decimals_are_accepted_as_limits(places):
    most = (2**53 - 1) / 10**places
    rule = Number(min=-most, max=most, integer=False, places=places)
    assert rule.problem(most) is None
    assert rule.problem(-most) is None
    beyond = round(most * 1.01, places)
    with pytest.raises(ValidationError, match="too large"):
        Number(min=0, max=beyond, integer=False, places=places)


@given(st.integers(1, 15), st.data())
def test_the_decimals_agree_with_the_shortest_way_to_write_a_number(places, data):
    most = (2**53 - 1) // 10**places
    rule = Number(min=-most, max=most, integer=False, places=places)
    unit = data.draw(st.integers(-most * 10**places, most * 10**places))
    assert rule.problem(unit / 10**places) is None
    value = data.draw(st.floats(-most, most))
    digits = Decimal(repr(value)).normalize().as_tuple().exponent
    assert isinstance(digits, int)
    assert (rule.problem(value) is None) == (-digits <= places)


@pytest.mark.parametrize(
    "field",
    [
        {"min": 0, "max": 1, "places": 2},
        {"min": 0, "max": 1, "integer": True, "places": 2},
        {"min": 0, "max": 1, "integer": False, "places": 0},
        {"min": 0, "max": 1, "integer": False, "places": 16},
        {"min": 0, "max": 1.005, "integer": False, "places": 2},
        {"min": 0, "max": 1.006, "integer": False, "places": 2},
        {"min": 0, "max": 2**53 / 100, "integer": False, "places": 2},
        {"min": 0, "max": 2**53 // 100 + 1, "integer": False, "places": 2},
        {"max_items": 1001, "each": {"x": {"options": [1]}}},
        {"min_items": 2, "max_items": 1, "each": {"x": {"options": [1]}}},
        {"max_items": 1, "each": {}},
        {"max_items": 1, "each": {"Bad": {"options": [1]}}},
        {"max_items": 1, "each": {"x": {"items": [1], "max_items": 1}}},
        {"max_items": 1, "each": {"x": ORDERS}},
        {**ORDERS, "items": [1]},
    ],
)
def test_a_wrong_decimal_or_list_is_refused(field):
    with pytest.raises(ValidationError):
        LegalAction.model_validate_json(json.dumps({"kind": "a", "fields": {"x": field}}))


def test_the_usual_values_are_not_written_as_null():
    assert "places" not in Number(min=0, max=1).model_dump(mode="json")
    assert Number(min=0, max=1, integer=False, places=2).model_dump(mode="json")["places"] == 2


def test_a_long_list_of_objects_is_checked_without_comparing_every_option():
    class Counted(int):
        compared = 0

        def __eq__(self, other):
            Counted.compared += 1
            return super().__eq__(other)

        __hash__ = int.__hash__

    rule = {"max_items": 1000, "each": {"n": {"options": list(range(1000))}}}
    assert problem([{"n": Counted(999)}] * 1000, rule) is None
    assert Counted.compared < 10_000


def test_the_shortest_list_and_repeats_are_checked():
    short = one({"items": [1, 2], "min_items": 1, "max_items": 2})
    assert violation({"kind": "a", "x": []}, short) is not None
    again = one({"items": [1, 2], "max_items": 3, "repeats": True})
    assert violation({"kind": "a", "x": [1, 1, 1]}, again) is None


@pytest.mark.parametrize(
    ("item", "reply", "legal"),
    [(1.0, 1, True), (1, True, False), ([1, 2], [2, 1], False), ({"a": [1]}, {"a": [1.0]}, True)],
)
def test_items_of_a_list_compare_as_json_values(item, reply, legal):
    rule = one({"items": [item, "other"], "max_items": 2})
    assert (violation({"kind": "a", "x": ["other", reply]}, rule) is None) == legal


def test_equal_numbers_are_the_same_item():
    with pytest.raises(ValidationError, match="items must be different"):
        one({"items": [1, 1.0], "max_items": 2})


def test_a_long_list_is_checked_without_comparing_every_pair():
    class Counted(int):
        compared = 0

        def __eq__(self, other):
            Counted.compared += 1
            return super().__eq__(other)

        __hash__ = int.__hash__

    rule = one({"items": list(range(1000)), "max_items": 1000, "repeats": True})
    reply: list[JsonValue] = [Counted(999)] * 1000
    assert violation({"kind": "a", "x": reply}, rule) is None
    assert Counted.compared < 10_000


def test_the_fields_of_a_rule_say_which_kind_it_is():
    kinds = {
        Number: {"min": 0, "max": 5},
        Option: {"options": [1, 2]},
        Items: {"items": [1, 2], "max_items": 1},
        ListOf: {"max_items": 1, "each": {"n": {"options": [1]}}},
    }
    for kind, fields in kinds.items():
        action = LegalAction.model_validate_json(json.dumps({"kind": "a", "fields": {"x": fields}}))
        assert type(action.fields["x"]) is kind
        for other in kinds.keys() - {kind}:
            with pytest.raises(ValidationError):
                other.model_validate(fields)
            with pytest.raises(ValidationError):
                other.model_validate({**kinds[other], **fields})
