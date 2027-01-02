"""Marking hidden values, and masking them for each viewer."""

import json
import re
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import JsonValue

from ergodiac.core.hidden import MAX_DEPTH, JsonObject, check, hidden, mask, reveal

SPEC = Path(__file__).parents[2] / "specs" / "replay" / "hidden-values.md"
REDACTED: JsonObject = {"$redacted": True}
PRIVATE = "swordfish"


def text(value):
    # Python thinks that True == 1 == 1.0. As JSON text they differ.
    return json.dumps(value, sort_keys=True)


def nest(value, levels) -> JsonValue:
    for _ in range(levels):
        value = [value]
    return value


def nest_in_objects(value, levels) -> JsonValue:
    for _ in range(levels):
        value = {"a": value}
    return value


def test_a_marker_lists_each_seat_once_in_order():
    assert hidden("7h", [2, 0, 2]) == {"$hidden": {"visible_to": [0, 2], "value": "7h"}}
    assert hidden("7h", iter(())) == {"$hidden": {"visible_to": [], "value": "7h"}}


@pytest.mark.parametrize("seats", [[-1], [0, -1], [True], [1.0], ["0"], "0", [None]])
def test_only_seats_can_see_a_value(seats):
    with pytest.raises(ValueError, match="not a seat") as error:
        hidden(PRIVATE, seats)
    assert PRIVATE not in str(error.value)


def test_the_example_in_the_specification():
    example = SPEC.read_text(encoding="utf-8").split("## Example")[1]
    blocks = re.findall(r"```json\n(.*?)```", example, re.DOTALL)
    state, seat_0, seat_1, spectator = map(json.loads, blocks)
    check(state, 2)
    assert mask(state, 0) == seat_0
    assert mask(state, 1) == seat_1
    assert mask(state, None) == spectator
    assert reveal(state) == {"turn": 1, "hands": [["2c", "Kd"], ["7h"]], "deck_top": "As"}


def test_an_inner_marker_needs_both_lists():
    state = hidden({"suit": "h", "rank": hidden(7, [1, 2])}, [0, 1])
    assert mask(state, 0) == {"suit": "h", "rank": REDACTED}
    assert mask(state, 1) == {"suit": "h", "rank": 7}
    assert mask(state, 2) == REDACTED
    assert mask(state, None) == REDACTED
    assert mask(hidden(hidden(7, [1]), [0]), 0) == REDACTED


def test_what_is_already_redacted_stays():
    state: JsonValue = [REDACTED, hidden(REDACTED, [0])]
    assert mask(state, 0) == [REDACTED, REDACTED]
    assert reveal(state) == [REDACTED, REDACTED]


def test_the_result_shares_nothing_with_the_input():
    state: JsonObject = {"hand": hidden(["7h"], [0]), "table": []}
    for shown in (mask(state, 0), reveal(state)):
        assert isinstance(shown, dict)
        for part in shown.values():
            assert isinstance(part, list)
            part.append("2c")
    assert state == {"hand": hidden(["7h"], [0]), "table": []}


MALFORMED = [
    {"$hidden": PRIVATE},
    {"$hidden": None},
    {"$hidden": [[0], PRIVATE]},
    {"$hidden": {"value": PRIVATE}},
    {"$hidden": {"visible_to": [0]}},
    {"$hidden": {"visible_to": [0], "value": PRIVATE, "note": 1}},
    {"$hidden": {"visible_to": 0, "value": PRIVATE}},
    {"$hidden": {"visible_to": None, "value": PRIVATE}},
    {"$hidden": {"visible_to": "0", "value": PRIVATE}},
    {"$hidden": {"visible_to": [True], "value": PRIVATE}},
    {"$hidden": {"visible_to": [0.0], "value": PRIVATE}},
    {"$hidden": {"visible_to": ["0"], "value": PRIVATE}},
    {"$hidden": {"visible_to": [[0]], "value": PRIVATE}},
    {"$hidden": {"visible_to": [-1], "value": PRIVATE}},
    {"$hidden": {"visible_to": [1, 0], "value": PRIVATE}},
    {"$hidden": {"visible_to": [0, 0], "value": PRIVATE}},
    {"$hidden": {"visible_to": [0, 0, 1], "value": PRIVATE}},
    {"$hidden": {"visible_to": [0], "value": PRIVATE}, "x": 1},
    {"$hidden": {"visible_to": [0], "value": PRIVATE}, "$redacted": True},
    {"$redacted": False},
    {"$redacted": 1},
    {"$redacted": PRIVATE},
    {"$redacted": True, "x": PRIVATE},
    {"$Hidden": {"visible_to": [0], "value": PRIVATE}},
    {"$" + PRIVATE: 1},
    {"$": PRIVATE},
    {"x": 1, "$ref": PRIVATE},
    {1: PRIVATE},
    (hidden(PRIVATE, [0]),),
    {PRIVATE},
]


@pytest.mark.parametrize("bad", MALFORMED)
def test_malformed_data_is_refused_wherever_it_is(bad):
    places: list[JsonValue] = [
        bad,
        {"a": [bad]},
        hidden(bad, [0]),
        hidden([hidden(bad, [])], []),
    ]
    for state in places:
        for show in (
            reveal,
            lambda state: mask(state, 0),
            lambda state: mask(state, None),
            lambda state: check(state, 2),
        ):
            with pytest.raises(ValueError, match=r"\$|JSON|key|visible_to") as error:
                show(state)
            assert PRIVATE not in str(error.value)


@pytest.mark.parametrize("seat", [-1, True, False])
def test_a_viewer_is_a_seat_or_nobody(seat):
    with pytest.raises(ValueError, match="not a seat"):
        mask(hidden(1, [0, 1]), seat)


def test_a_game_names_only_players_and_redacts_nothing():
    check([hidden(1, [0, 1]), hidden(2, [])], 2)
    for state in (
        hidden(PRIVATE, [2]),
        hidden(PRIVATE, [7]),
        hidden([hidden(PRIVATE, [0, 2])], []),
    ):
        with pytest.raises(ValueError, match="match of 2 players") as error:
            check(state, 2)
        assert PRIVATE not in str(error.value)
    for state in (REDACTED, hidden([REDACTED], [])):
        with pytest.raises(ValueError, match="already redacted"):
            check(state, 2)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), 2**53, -(2**53), "\ud800"])
def test_a_game_sends_only_what_every_language_reads(bad):
    check([2**53 - 1, 1 - 2**53, 1e300], 1)
    for state in (bad, hidden([bad], [])):
        with pytest.raises(ValueError, match=r"JSON numbers|2\*\*53|surrogate"):
            check(state, 1)


def test_the_depth_limit():
    loop = []
    loop.append(loop)
    deepest = [
        nest(1, MAX_DEPTH),
        nest_in_objects(1, MAX_DEPTH),
        nest(hidden(1, [0]), MAX_DEPTH - 2),
        hidden(nest(1, MAX_DEPTH - 2), [0]),
    ]
    too_deep = [
        nest(1, MAX_DEPTH + 1),
        nest(hidden([], [0]), MAX_DEPTH - 2),
        hidden(nest(1, MAX_DEPTH - 1), []),
        nest(1, 100_000),
        nest_in_objects(1, MAX_DEPTH + 1),
        nest_in_objects(1, 100_000),
        loop,
    ]
    for state in deepest:
        check(state, 1)
        assert mask(state, 0) == reveal(state)
    for state in too_deep:
        for show in (reveal, lambda s: mask(s, None), lambda s: check(s, 1)):
            with pytest.raises(ValueError, match="nested more than 64 deep"):
                show(state)


PLAYERS = 3
viewers = st.sampled_from([None, *range(PLAYERS)])
keys = st.sampled_from(["hand", "deck", "a$", "value", "visible_to", ""])
leaves = st.none() | st.booleans() | st.integers(-9, 9) | st.floats(-1, 1) | st.text(max_size=3)


def seats(*, include=None, exclude=None):
    others = [seat for seat in range(PLAYERS) if seat not in (include, exclude)]
    chosen = st.sets(st.sampled_from(others))
    return chosen if include is None else chosen.map(lambda some: some | {include})


def structures(leaf, *markers):
    """Trees of lists and objects, with some markers in them. The top is always an object."""
    tree = st.recursive(
        leaf,
        lambda inner: st.one_of(
            st.lists(inner, max_size=3),
            st.dictionaries(keys, inner, max_size=3),
            *(st.builds(hidden, inner, marker) for marker in markers),
        ),
        max_leaves=8,
    )
    top = st.one_of(*(st.builds(hidden, tree, marker) for marker in markers))
    return st.fixed_dictionaries({"top": top, "rest": st.lists(tree, max_size=3)})


states = structures(leaves, seats())


class Hole:
    """A place in a state that is filled in with one of two values."""

    def __init__(self, first, second):
        self.values = (first, second)

    def __repr__(self):
        return f"Hole{self.values}"


def fill(tree, which):
    if isinstance(tree, Hole):
        return tree.values[which]
    if isinstance(tree, list):
        return [fill(item, which) for item in tree]
    if isinstance(tree, dict):
        return {key: fill(item, which) for key, item in tree.items()}
    return tree


def pairs(viewer):
    """A viewer, and two states that differ only where that viewer may not look."""
    secrets = st.builds(hidden, states | leaves, seats(exclude=viewer))
    holes = st.builds(Hole, secrets, secrets)
    trees = structures(leaves | holes, seats(include=viewer))
    whole = st.fixed_dictionaries({"secret": holes, "tree": trees})
    return whole.map(lambda tree: (viewer, fill(tree, 0), fill(tree, 1)))


@given(viewers.flatmap(pairs))
def test_what_a_viewer_may_not_see_makes_no_difference(pair):
    viewer, first, second = pair
    assert text(mask(first, viewer)) == text(mask(second, viewer))


@given(states, viewers)
def test_masking_again_changes_nothing(state, viewer):
    once = mask(state, viewer)
    assert text(mask(once, viewer)) == text(once)
    assert text(reveal(once)) == text(once)


@given(states, viewers)
def test_no_hidden_marker_remains_and_the_input_is_unchanged(state, viewer):
    before = text(state)
    check(state, PLAYERS)
    assert '"$hidden"' not in text(mask(state, viewer))
    assert '"$hidden"' not in text(reveal(state))
    assert text(state) == before


@given(structures(leaves, seats(include=1)))
def test_a_viewer_in_every_marker_sees_everything(state):
    assert text(mask(state, 1)) == text(reveal(state))


def same_shape(state, shown):
    if isinstance(state, dict) and "$hidden" in state:
        return shown == REDACTED
    if isinstance(state, dict):
        return state.keys() == shown.keys() and all(same_shape(state[k], shown[k]) for k in state)
    if isinstance(state, list):
        return len(state) == len(shown) and all(map(same_shape, state, shown))
    return text(state) == text(shown)


@given(states)
def test_everything_outside_a_marker_is_kept(state):
    assert same_shape(state, mask(state, None))
