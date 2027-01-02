"""The author's side of a game: helpers, and what a mistake tells the author."""

import dataclasses
import enum
import random
import re
import sys
from typing import Any, cast

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import BaseModel, JsonValue
from take_stones import TakeStones, TakeStonesConfig

from ergodiac.core.boundary import ConfigError, GameError, Reply, plain
from ergodiac.core.env import (
    Environment,
    InputModel,
    Outcome,
    OutputModel,
    Properties,
    allow,
    allow_any,
    decimal,
    hidden,
    integer,
    list_of,
    number,
    one_of,
    some_of,
)
from ergodiac.core.env.choices import simplest
from ergodiac.core.legal import violation
from ergodiac.core.local import GameSide, connect, new_game
from ergodiac.core.seeds import MasterSeed

SEED = MasterSeed("ab" * 32).game_seed()
BAD: Any = None
"""Stands for data of a wrong type, which the author's editor may not catch."""
BADLIST: Any = [1, 0]


class Suit(enum.Enum):
    HEARTS = 1


class Float64(float):
    """Like a NumPy number: it is a float, and yet not one."""


def game(**members: object) -> Any:
    """Make a game that is right except for these members."""
    return type("Game", (TakeStones,), members)


def play(kind: Any, settings: dict[str, object] | None = None) -> Any:
    """Play a match of default actions, and return every position."""
    host = connect(kind, settings)
    positions = [host.start(2, SEED)]
    while not positions[-1].over:
        assert len(positions) < 50
        requests = positions[-1].requests
        for request in requests:
            assert request.default is not None
            assert host.problem(request.seat, request.default) is None
        positions.append(
            host.step([Reply(seat=r.seat, action=r.default) for r in requests]),
        )
    return positions


def answer(value: Any):
    return lambda self, *args: value


def during_apply(mistake) -> dict[str, object]:
    def apply(self, turn):
        mistake(self)
        TakeStones.apply(self, turn)

    return {"apply": apply}


@pytest.mark.parametrize(
    ("members", "message"),
    [
        # A forgotten return.
        ({"to_act": answer(None)}, "to_act must return a dict, .* None. Is a return missing"),
        ({"observe": answer(None)}, "observe must return a dict, .*Is a return missing"),
        ({"legal": answer(None)}, "legal must return a list, .*Is a return missing"),
        ({"is_over": answer(None)}, "is_over must return True or False, .*Is a return missing"),
        ({"state": answer(None)}, "state must return a dict, .*Is a return missing"),
        # Another type.
        ({"to_act": answer([0])}, "to_act must return a dict"),
        ({"to_act": answer({})}, "to_act returned nobody, but is_over is False"),
        ({"to_act": answer({2: "take"})}, "to_act has a seat .* from 0 to 1"),
        ({"to_act": answer({3: "take"})}, "to_act has a seat .* from 0 to 1"),
        ({"to_act": answer({-1: "take"})}, "to_act has a seat .* from 0 to 1"),
        ({"to_act": answer({"0": "take"})}, "to_act has a seat that is not a whole number"),
        ({"to_act": answer({True: "take"})}, "to_act has a seat that is not a whole number"),
        ({"to_act": answer({0: 1})}, "to_act must give each player a phase of small letters"),
        ({"to_act": answer({0: ""})}, "to_act must give each player a phase of small letters"),
        ({"to_act": answer({0: "a\n"})}, "to_act must give each player a phase of small letters"),
        ({"legal": lambda self, seat: [allow("take", n=one_of({1, 2}))]}, "legal failed: .*sorted"),
        ({"observe": answer([1])}, "observe must return a dict, not a value of type list"),
        ({"legal": answer(allow("take"))}, "legal must return a list"),
        ({"legal": answer([])}, "legal returned no actions"),
        ({"legal": answer(["take"])}, "legal must return a list of rules"),
        ({"legal": lambda self, seat: [allow("Take it")]}, "legal failed: .*short name of small"),
        ({"legal": lambda self, seat: [allow("take", n=BAD)]}, "legal failed: .*n needs a rule"),
        ({"legal": lambda self, seat: [allow("take", n=integer(2, 1))]}, "legal failed: .*min is"),
        ({"is_over": answer(0)}, "is_over must return True or False"),
        ({"default_action": answer("take")}, "default_action must return an action"),
        (
            {"default_action": answer({"kind": "take", "count": 9})},
            "default action is not legal: c",
        ),
        ({"Observation": type("Seen", (OutputModel,), {"__annotations__": {"a": int}})}, "observe"),
        # Data that is not plain.
        ({"observe": answer({"a": [0, {1}]})}, r"observation.a\[1\] is a set, .*sorted"),
        ({"observe": answer({"a": Float64(1)})}, "observation.a is a Float64, .*float"),
        ({"observe": answer({"a": Suit.HEARTS})}, r"observation.a is a Suit, .*\.value"),
        ({"observe": answer({"a": {1: 2}})}, "observation.a has a key of type int"),
        ({"observe": answer({"a": float("nan")})}, "observation.a is NaN"),
        ({"observe": answer({"a": hidden(7, [0])})}, r"observation.a is marked with hidden"),
        ({"state": answer({"a": 2**53})}, "state.a is a whole number beyond"),
        ({"state": answer({"a": 10**5000})}, "state.a is a whole number beyond"),
        ({"state": answer({"a": "\ud800"})}, "state.a has half of a surrogate pair"),
        ({"state": answer({"a": object()})}, "state.a is a object, which is not plain"),
        # A failure in the author's code, or an attempt to leave.
        (during_apply(lambda self: self.nothing), "apply failed: AttributeError: .*nothing"),
        (during_apply(lambda self: sys.exit(3)), "apply failed: SystemExit"),
        # A name that belongs to the library.
        (during_apply(lambda self: setattr(self, "players", [1])), "self.players belongs to"),
        (during_apply(lambda self: setattr(self, "config", None)), "self.config belongs to"),
        (during_apply(lambda self: setattr(self, "rng", random)), "self.rng belongs to"),
        (during_apply(lambda self: setattr(self, "state", {})), "self.state belongs to"),
        (during_apply(lambda self: setattr(self.config, "stones", 1)), "apply failed: .*frozen"),
        # Events and messages.
        (during_apply(lambda self: self.emit("Card drawn")), "emit needs a kind of small"),
        (during_apply(lambda self: self.emit(5)), "emit needs a kind of small"),
        (during_apply(lambda self: self.emit("a", [])), "emit: a needs a payload with names"),
        (during_apply(lambda self: self.emit("a", {"b": {1}})), "emit: a.b is a set"),
        (during_apply(lambda self: self.emit("a", visible_to=1)), "emit: a needs visible_to"),
        (during_apply(lambda self: self.emit("a", visible_to=[2])), "emit: a needs visible_to"),
        (during_apply(lambda self: self.emit("a", visible_to=[3])), "emit: a needs visible_to"),
        (during_apply(lambda self: self.emit("a", visible_to=[-1])), "emit: a needs visible_to"),
        (during_apply(lambda self: self.debug(5)), "debug needs text"),
    ],
)
def test_a_mistake_is_explained(members, message):
    with pytest.raises(GameError, match=message):
        _ = play(game(**members))


@pytest.mark.parametrize(
    ("result", "message"),
    [
        (lambda: None, "outcome must return an Outcome, not None. Is a return missing"),
        (lambda: (1, 0), "outcome must return an Outcome, not a value of type tuple"),
        (lambda: Outcome(scores=BADLIST, reason="x"), "outcome failed: .*valid tuple"),
        (lambda: Outcome(scores=(1, 0), reason="All done"), "outcome failed: .*short name"),
        (lambda: Outcome(scores=(1,), reason="x"), "one score for each player"),
    ],
)
def test_a_mistake_in_the_result_is_explained(result, message):
    host = connect(game(outcome=lambda self: result()))
    _ = host.start(2, SEED)
    with pytest.raises(GameError, match=message):
        _ = host.stop()


def test_a_failure_keeps_the_original_error_and_a_short_message():
    error = ValueError("x" * 10_000)

    def setup(self):
        raise error

    with pytest.raises(GameError) as caught:
        _ = play(game(setup=setup))
    assert caught.value.__cause__ is error
    assert len(str(caught.value)) < 600


def test_a_class_that_is_not_complete_is_refused():
    properties = TakeStones.properties
    with pytest.raises(GameError, match="needs properties"):
        _ = connect(game(properties={"name": "x"}))
    unfinished = type("Unfinished", (Environment,), {"properties": properties, "setup": answer(0)})
    with pytest.raises(GameError, match="does not define apply, is_over, legal"):
        _ = connect(unfinished)
    with pytest.raises(GameError, match="has its own __init__"):
        _ = connect(cast("Any", dataclasses.dataclass(game())))
    mixin = type("Mixin", (), {"__init__": answer(None)})
    with pytest.raises(GameError, match="has its own __init__"):
        _ = connect(cast("Any", type("Mixed", (mixin, TakeStones), {})))


async def later(self, turn):
    """Do nothing."""


def bit_by_bit(self, turn):
    yield turn


@pytest.mark.parametrize(
    ("members", "message"),
    [
        ({"__init__": answer(None)}, "cannot replace __init__. Use setup"),
        ({"emit": answer(None)}, "cannot replace emit"),
        ({"take_messages": answer(None)}, "cannot replace take_messages"),
        ({"apply": later}, "apply is async"),
        ({"apply": bit_by_bit}, "apply uses yield"),
        ({"Config": BaseModel}, "must be a class based on InputModel"),
        ({"Config": {"stones": 1}}, "must be a class based on InputModel"),
    ],
)
def test_a_class_that_could_not_work_cannot_be_written(members, message):
    with pytest.raises(TypeError, match=message):
        _ = game(**members)


def test_settings_in_the_brackets_must_be_checked_ones():
    class Loose(BaseModel):
        stones: int = 1

    with pytest.raises(TypeError, match="must be a class based on InputModel"):

        class _Game(Environment[cast("Any", Loose)]):
            pass


class More(TakeStonesConfig):
    extra: int = 1


class NoSettings(Environment):
    properties = Properties(name="none", rules_version=1, min_players=1, max_players=1)


class Family[C: TakeStonesConfig](Environment[C]):
    pass


class Member(Family[More]):
    pass


class Child(Member):
    pass


def test_what_a_game_says_about_itself_has_limits():
    least = {"name": "a", "rules_version": 1, "min_players": 1, "max_players": 1}
    most = {"max_players": 1000, "max_steps": 1_000_000, "max_bytes": 1 << 20}
    _ = Properties.model_validate(least | most)
    _ = Properties.model_validate(least | {"max_steps": 1, "max_step_ms": 1, "max_bytes": 1})
    # docs/writing-a-game.md promises these to a game that says nothing else.
    usual = {"max_steps": 10_000, "max_step_ms": 1000, "max_bytes": 262_144}
    flags = {"higher_score_wins": True, "handles_faults": False, "background_thinking": False}
    assert Properties.model_validate(least).model_dump() == least | usual | flags
    low = ("rules_version", "min_players", "max_steps", "max_step_ms", "max_bytes")
    beyond = [{name: 0} for name in low] + [{name: n + 1} for name, n in most.items()]
    for wrong in [*beyond, {"min_players": 2}]:
        with pytest.raises(ValueError, match="1 validation error"):
            _ = Properties.model_validate(least | wrong)


def test_the_settings_type_is_found():
    assert NoSettings.Config.model_fields == {}
    assert Member.Config is Child.Config is More
    assert play(game(Config=More), {"extra": 2, "stones": 3})[-1].over
    with pytest.raises(ConfigError, match="stones"):
        _ = play(game(Config=More), {"stones": 0})


def test_settings_that_fail_in_their_own_code_are_the_games_mistake():
    class Broken(InputModel):
        def model_post_init(self, context: object) -> None:
            raise KeyError

    with pytest.raises(GameError, match="Config failed: KeyError"):
        _ = connect(game(Config=Broken))


def test_an_event_keeps_what_it_held_when_it_was_announced():
    def mistake(self):
        hand = [1, 2]
        self.emit("dealt", {"hand": hidden(hand, [1, 0])}, visible_to={1, 0})
        hand.clear()

    event = play(game(**during_apply(mistake)))[1].events[0]
    assert event.payload == {"hand": {"$hidden": {"visible_to": [0, 1], "value": [1, 2]}}}
    assert event.visible_to == (0, 1)


def test_attributes_with_other_names_are_free():
    def own(self):
        self.emitted, self._emitted, self._notes = 1, 2, 3
        self.emit("noted")
        self.debug("text")

    position = play(game(**during_apply(own)))[1]
    assert [event.kind for event in position.events] == ["noted", "taken"]
    assert position.debug == ("text",)


def draws(self, *args):
    return self.rng.stream("oops").random() and None


def announces(self, *args):
    self.emit("oops")


@pytest.mark.parametrize("act", [draws, announces])
@pytest.mark.parametrize("question", ["refuse", "default_action", "outcome"])
def test_a_question_that_changes_the_match_is_found(act, question):
    def outcome(self):
        act(self)
        return Outcome(scores=(1, 0), reason="x")

    asked = {"legal": lambda self, seat: [allow_any("take")], "refuse": answer(None)}
    host = connect(game(**{**asked, question: outcome if question == "outcome" else act}))
    with pytest.raises(GameError, match="only setup and apply may draw"):  # noqa: PT012  # reason: each question is asked at another moment
        [request] = host.start(2, SEED).requests
        _ = host.problem(request.seat, {"kind": "take"}) if question == "refuse" else host.stop()


def test_a_free_rule_needs_refuse():
    with pytest.raises(GameError, match="allow_any needs a refuse method"):
        _ = play(game(legal=answer([allow_any("take")])))


def test_the_default_action_must_pass_refuse():
    free = {"legal": answer([allow_any("take")]), "refuse": answer("no count")}
    host = connect(game(**free, default_action=answer({"kind": "take"})))
    with pytest.raises(GameError, match="refuse does not accept default_action: no count"):
        _ = host.start(2, SEED)


def test_a_new_game_is_the_same_each_time():
    first, again = (new_game(TakeStones, players=2, seed=3) for _ in range(2))
    assert first.state() == again.state()
    assert {new_game(TakeStones, players=2, seed=n).turn for n in range(20)} == {0, 1}
    assert new_game(TakeStones, TakeStonesConfig(stones=4), players=2).stones == 4


@pytest.mark.parametrize("reason", ["", False, 1, "\ud800"])
def test_refuse_must_give_a_reason_in_words(reason):
    host = connect(
        game(legal=lambda self, seat: [allow_any("take")], refuse=answer(reason)),
    )
    [request] = host.start(2, SEED).requests
    assert request.default is None
    with pytest.raises(GameError, match="refuse"):
        _ = host.problem(request.seat, {"kind": "take"})


def test_a_player_who_forfeited_is_added_to_the_result_and_not_asked_again():
    def apply(self, turn):
        self.over = not turn.forfeits
        self.turn = 1 - next(iter(turn.forfeits), 0)

    def outcome(self):
        return Outcome(scores=(0, 0), reason="x", forfeits=(self.turn,))

    members: dict[str, Any] = {"apply": apply, "is_over": lambda self: getattr(self, "over", False)}
    host = connect(game(**members, outcome=outcome))
    [first] = host.start(2, SEED).requests
    [second] = host.step([Reply(seat=first.seat, forfeit=True)]).requests
    assert second.seat != first.seat
    assert host.stop().forfeits == (0, 1)

    host = connect(game(is_over=answer(value=False), apply=answer(None)))
    [first] = host.start(2, SEED).requests
    with pytest.raises(GameError, match=f"to_act asked player {first.seat}, who forfeited"):
        _ = host.step([Reply(seat=first.seat, forfeit=True)])


def test_a_fault_reaches_apply():
    seen = []
    properties = TakeStones.properties.model_copy(update={"handles_faults": True})
    members = {"properties": properties, "apply": lambda self, turn: seen.append(turn)}
    host = connect(game(**members))
    [request] = host.start(2, SEED).requests
    _ = host.step([Reply(seat=request.seat, fault="limit_exceeded")])
    _ = host.step([Reply(seat=request.seat, fault="timeout", busy=True)])
    assert (seen[0].actions, seen[0].faults) == ({}, {request.seat: "limit_exceeded"})
    assert (seen[0].busy, seen[1].busy) == (frozenset(), {request.seat})


# The helpers for legal actions.


@pytest.mark.parametrize(
    ("rule", "good", "bad"),
    [
        (integer(0, 10, step=5), [0, 5, 10], [3, 11, 5.0, True, "5", None]),
        (number(0, 1.5), [0, 0.75, 1.5], [-0.1, 2, True, "1"]),
        (one_of([(2, 5), "a", None, 1]), [[2, 5], "a", None, 1], [[5, 2], True, "b"]),
        (some_of([1, 2, 3], at_most=2), [[], [3, 1]], [[1, 1], [1, 2, 3], [4], 1]),
        (some_of([1, 2], at_most=3, at_least=2, repeats=True), [[1, 1], [2, 1, 2]], [[1], [3, 3]]),
        (some_of([(1, 2)], at_most=1), [[[1, 2]]], [[1, 2]]),
        (decimal(-1, 1.5), [0, -0.07, 1.5, 1.0], [0.125, 1.51, 0.1 + 0.2, True, "1"]),
        (decimal(0, 1, places=1), [0.3, 1], [0.25]),
        (
            list_of(at_least=1, at_most=2, n=integer(0, 3), good=one_of(["a", (1, 2)])),
            [[{"n": 1, "good": "a"}], [{"good": [1, 2], "n": 3}] * 2],
            [[], [{"n": 1}], [{"n": 1, "good": "b"}], [{"n": 1, "good": "a"}] * 3, {}],
        ),
    ],
)
def test_a_helper_allows_what_it_says(rule, good, bad):
    legal = [allow("play", x=rule)]
    for value in good:
        assert violation({"kind": "play", "x": value}, legal) is None
    for value in bad:
        assert violation({"kind": "play", "x": value}, legal) is not None


def test_allow_without_fields_and_allow_any():
    assert violation({"kind": "fold"}, [allow("fold")]) is None
    assert violation({"kind": "fold", "x": 1}, [allow("fold")]) is not None
    assert violation({"kind": "fold", "x": 1}, [allow_any("fold")]) is None


@pytest.mark.parametrize("value", [{1}, Suit.HEARTS, Float64(1), hidden(1, [0])])
def test_choices_must_be_plain(value):
    with pytest.raises(GameError, match="value 1 in legal"):
        _ = one_of([0, value])
    with pytest.raises(GameError, match="value 1 in legal"):
        _ = some_of([0, value], at_most=1)


def test_a_list_holds_only_simple_rules():
    with pytest.raises(TypeError, match="cards is a list inside a list"):
        _ = list_of(at_most=2, cards=cast("Any", some_of([1], at_most=1)))
    with pytest.raises(TypeError, match="more is a list inside a list"):
        _ = list_of(at_most=2, more=cast("Any", list_of(at_most=1, n=integer(0, 1))))
    with pytest.raises(TypeError, match="side needs a rule"):
        _ = list_of(at_most=2, side=cast("Any", ["buy", "sell"]))


def test_the_fields_of_a_list_can_be_a_dictionary():
    n = integer(0, 3)
    assert list_of({"n": n}, at_most=2) == list_of(at_most=2, n=n)
    legal = [allow("play", x=list_of({"at_most": n, "at_least": n, "fields": n}, at_most=1))]
    item: JsonValue = {"at_most": 1, "at_least": 2, "fields": 3}
    assert violation({"kind": "play", "x": [item]}, legal) is None
    assert violation({"kind": "play", "x": [item, item]}, legal) is not None
    with pytest.raises(TypeError, match="not both"):
        _ = list_of({"n": n}, at_most=2, m=n)
    with pytest.raises(TypeError, match="n needs a rule"):
        _ = list_of({"n": cast("Any", 3)}, at_most=2)
    with pytest.raises(TypeError, match="n is a list inside a list"):
        _ = list_of({"n": cast("Any", some_of([1], at_most=1))}, at_most=2)


PLAIN = st.none() | st.booleans() | st.integers(-9, 9) | st.text("ab", max_size=2)
WHOLE = st.integers(1 - 2**53, 2**53 - 1)
OPTIONS = st.lists(PLAIN | st.tuples(PLAIN, PLAIN), min_size=1, max_size=6, unique_by=repr)


@st.composite
def lists(draw):
    items = draw(OPTIONS)
    repeats = draw(st.booleans())
    least = draw(st.integers(0, 9 if repeats else len(items)))
    return some_of(items, at_least=least, at_most=draw(st.integers(least, 12)), repeats=repeats)


@st.composite
def decimals(draw):
    places = draw(st.integers(1, 15))
    ends = sorted(draw(WHOLE) / 10**places for _ in range(2))
    return decimal(*ends, places=places)


SIMPLE = st.one_of(
    st.tuples(WHOLE, WHOLE, st.integers(1, 9)).map(
        lambda t: integer(min(t[:2]), max(t[:2]), step=t[2])
    ),
    st.tuples(*[st.floats(-1e300, 1e300)] * 2).map(lambda pair: number(min(pair), max(pair))),
    OPTIONS.map(one_of),
    decimals(),
)
OBJECTS = st.builds(
    lambda each, least, more: list_of(at_least=least, at_most=least + more, **each),
    st.dictionaries(st.sampled_from(["x", "y"]), SIMPLE, min_size=1),
    st.integers(0, 3),
    st.integers(0, 3),
)
RULES = SIMPLE | lists() | OBJECTS
ACTIONS = st.builds(
    lambda kind, fields: allow(kind, **fields),
    st.sampled_from(["bid", "play"]),
    st.dictionaries(st.sampled_from(["x", "y"]), RULES),
)


@given(st.lists(ACTIONS | st.just(allow_any("orders")), min_size=1, max_size=4))
def test_the_simplest_action_is_always_legal(legal):
    action = simplest(legal)
    assert (action is None) == all(rule.free for rule in legal)
    if action is not None:
        assert violation(action, legal) is None


def test_the_simplest_action_takes_the_first_values():
    two = some_of(["c", "d"], at_most=3, at_least=2, repeats=True)
    assert simplest([allow("a", x=one_of("abc"), y=two)]) == {"kind": "a", "x": "a", "y": ["c"] * 2}


@given(st.recursive(PLAIN, lambda v: st.lists(v) | st.dictionaries(st.text("ab"), v), max_leaves=9))
def test_plain_data_is_copied_as_it_is(value):
    copy = plain(value, "it")
    assert copy == value
    assert copy is not value or not isinstance(value, list | dict)


def test_plain_data_stops_at_the_same_depth_as_the_host():
    deep: object = 1
    for _ in range(63):
        deep = [deep]
    # The state itself is one level.
    assert play(game(state=answer({"a": deep})))[-1].over
    with pytest.raises(GameError, match=re.escape("is nested more than 64 deep")):
        _ = play(game(state=answer({"a": [deep]})))


def test_two_matches_in_one_process_do_not_meet():
    first, second = connect(TakeStones), connect(TakeStones)
    here, there = first.start(2, SEED), second.start(2, SEED)
    assert here == there
    [request] = here.requests
    _ = first.step([Reply(seat=request.seat, action={"kind": "take", "count": 3})])
    after = second.step([Reply(seat=request.seat, action={"kind": "take", "count": 1})])
    assert after.state["stones"] == 14


def test_a_command_before_the_start_is_a_clear_error():
    with pytest.raises(GameError, match="the match has not started"):
        _ = GameSide(TakeStones).exchange(b'{"call":"stop"}')
