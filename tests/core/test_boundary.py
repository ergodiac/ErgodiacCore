"""The runner's side of a game, against games that send anything at all."""

import json
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError
from take_stones import TakeStones

from ergodiac.core.boundary import (
    ConfigError,
    GameError,
    Host,
    RefuseError,
    Reply,
    Start,
    Step,
    explain,
    plain,
)
from ergodiac.core.hidden import check, hidden
from ergodiac.core.legal import Violation
from ergodiac.core.local import GameSide, connect
from ergodiac.core.outcome import Outcome
from ergodiac.core.seeds import MasterSeed

SEED = MasterSeed("ab" * 32).game_seed()
ABOUT = json.loads(GameSide(TakeStones).exchange(b'{"call":"describe","config":{}}'))
REQUEST = {
    "seat": 0,
    "phase": "take",
    "observation": {},
    "legal": [{"kind": "take"}],
    "default": None,
}
POSITION: dict[str, Any] = {
    "requests": [REQUEST],
    "events": [],
    "draws": [],
    "state": {},
    "over": False,
    "outcome": None,
    "debug": [],
}
RESULT = {"scores": [1, 0], "reason": "done"}
END = {**POSITION, "requests": [], "over": True, "outcome": RESULT}
FREE = {**REQUEST, "legal": [{"kind": "take", "free": True}]}
CARD = "ace of spades"
MARKER = {"$hidden": {"visible_to": [0], "value": CARD}}
OUT = Reply(seat=0, forfeit=True)


def dump(answer: object) -> bytes:
    return (
        answer if isinstance(answer, bytes) else json.dumps(answer, separators=(",", ":")).encode()
    )


def nested(depth: int) -> list[Any]:
    value: list[Any] = []
    for _ in range(depth):
        value = [value]
    return value


def play(*answers: object, about: dict[str, object] | None = None) -> Host:
    """Meet a game that gives these answers, whatever it is asked."""
    left = [{**ABOUT, **(about or {})}, *answers]
    return Host(lambda _: dump(left.pop(0)), {})


def started(*answers: object, first: object = POSITION) -> Host:
    host = play(first, *answers)
    _ = host.start(2, SEED)
    return host


def asked(**changes: object) -> dict[str, object]:
    return {**POSITION, "requests": [{**REQUEST, **changes}]}


def happened(**changes: object) -> dict[str, object]:
    return {**POSITION, "events": [{"kind": "a", "payload": {}, "visible_to": None, **changes}]}


def choice(field: object) -> dict[str, object]:
    return asked(legal=[{"kind": "take", "fields": {"x": field}}])


def ended(**changes: object) -> dict[str, object]:
    return {**END, "outcome": {**RESULT, **changes}}


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        (b"", "Invalid JSON"),
        (b"\xff\xfe", "Invalid JSON"),
        (b"[" * 100_000, "recursion limit"),
        (b"[" + b"9" * 9000 + b"]", "Invalid JSON"),
        ([], "should be an object"),
        ({**POSITION, "over": 0}, "over: "),
        ({**POSITION, CARD * 99: 1}, "Extra inputs"),
        ({**POSITION, "state": {"x": 2**53}}, "integers must be within"),
        ({**POSITION, "state": {"x": float("nan")}}, "NaN"),
        (json.dumps(POSITION).replace('"state": {}', '"state": {"x": 1e999}').encode(), "NaN"),
        ({**POSITION, "state": {"x": "\ud800"}}, "Invalid JSON"),
        ({**POSITION, "debug": ["\ud800"]}, "Invalid JSON"),
        ({**POSITION, "debug": [1]}, "debug.0"),
        ({**POSITION, "state": {"x": "y" * 300_000}}, "its limit is 262144"),
        ({**POSITION, "state": {"x": [0] * 100_001}}, "more than 100000 values"),
        ({**POSITION, "state": {"x": json.loads("[" * 70 + "]" * 70)}}, "more than 64 deep"),
        # Markers where they do not belong, or with the wrong form.
        (asked(observation=MARKER), "observation: keys that start with"),
        (asked(observation={"card": {"$redacted": True}}), "observation: keys that start with"),
        (asked(default={"kind": "take", "x": MARKER}), "default: keys that start with"),
        (choice({"options": [MARKER]}), "legal actions are wrong: keys that start with"),
        (choice({"items": [[MARKER]], "max_items": 1}), "legal actions are wrong: keys that start"),
        (ended(detail={"card": MARKER}), "detail: keys that start with"),
        ({**POSITION, "state": {"card": {"$hidden": CARD}}}, "marked wrongly"),
        ({**POSITION, "state": {"card": {"$redacted": True}}}, "already redacted"),
        (
            happened(payload={"$hidden": {"visible_to": [2], "value": CARD}}),
            "not in a match of 2",
        ),
        (happened(payload=MARKER), "mark the values in an event's payload"),
        # Numbers in places of their own.
        (choice({"min": 0, "max": 2**53}), "legal actions are wrong: integers"),
        (
            choice({"max_items": 1, "each": {"y": {"options": [MARKER]}}}),
            "legal actions are wrong: keys that start with",
        ),
        (
            choice({"max_items": 1, "each": {"y": {"min": 0, "max": 2**53}}}),
            "legal actions are wrong: integers",
        ),
        ({**POSITION, "draws": [{"stream": "a", "op": "b", "args": [2**60], "value": 1}]}, "draw"),
        (
            {**POSITION, "draws": [{"stream": "a", "op": "b", "args": [], "value": 1, CARD: 1}]},
            "Extra inputs",
        ),
        # Players.
        ({**POSITION, "requests": [REQUEST, REQUEST]}, "asked once"),
        ({**POSITION, "requests": [{**REQUEST, "seat": 1}, REQUEST]}, "in seat order"),
        ({**POSITION, "requests": [REQUEST, REQUEST, {**REQUEST, "seat": 1}]}, "asked once"),
        (asked(seat=2), "does not exist"),
        (asked(seat=9), "does not exist"),
        (asked(seat=True), "seat: "),
        (asked(phase=""), "phase: "),
        (asked(legal=[]), "legal: "),
        (asked(default={"kind": "pass"}), "player 0's default action is not legal: kind is not"),
        (happened(visible_to=[2]), "unknown player"),
        (happened(visible_to=[9]), "unknown player"),
        (happened(kind="ergodiac.started"), "short name of small letters"),
        ({**POSITION, "requests": []}, "until the game is over"),
        ({**END, "requests": [REQUEST]}, "until the game is over"),
        ({**END, "outcome": None}, "only at the end"),
        ({**POSITION, "outcome": RESULT}, "only at the end"),
        (ended(scores=[1]), "one score for each player"),
        (ended(scores=[1, 0, 0]), "one score for each player"),
        (ended(forfeits=[5]), "different players"),
    ],
)
def test_a_wrong_position_is_an_error_that_quotes_no_values(answer, message):
    host = play(answer)
    with pytest.raises(GameError, match=re.escape(message)) as caught:
        _ = host.start(2, SEED)
    assert CARD not in str(caught.value) or message == "Extra inputs"
    assert len(str(caught.value)) < 300
    # Nothing can go on after it.
    with pytest.raises(RuntimeError, match="no match is running"):
        _ = host.step([])
    with pytest.raises(RuntimeError, match="no match is running"):
        _ = host.stop()
    with pytest.raises(RuntimeError, match="one match"):
        _ = host.start(2, SEED)


JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats() | st.text(max_size=5),
    lambda inner: (
        st.lists(inner, max_size=4)
        | st.dictionaries(st.sampled_from([*POSITION, *REQUEST, "$hidden"]), inner, max_size=4)
    ),
    max_leaves=12,
)


@given(
    where=st.sampled_from([*POSITION, *REQUEST, "bytes"]), value=JSON, raw=st.binary(max_size=30)
)
def test_whatever_a_game_sends_only_a_game_error_comes_out(where, value, raw):
    if where == "bytes":
        answer: object = raw
    elif where in POSITION:
        answer = {**POSITION, where: value}
    else:
        answer = asked(**{where: value})
    host = play(answer, about={"max_bytes": 1 << 20})
    try:
        position = host.start(2, SEED)
    except GameError:
        return
    assert [request.seat for request in position.requests] == [0] or where in {"requests", "seat"}
    # What got through can be sent on.
    assert json.loads(position.model_dump_json())["over"] is False


UNREADABLE = [float("nan"), float("inf"), 2**53, -(2**53), "\ud800", {"\ud800": 1}]


@pytest.mark.parametrize("bad", UNREADABLE)
@pytest.mark.parametrize("inside", [lambda x: x, lambda x: [[x]], lambda x: hidden({"y": x}, [0])])
@pytest.mark.parametrize("place", ["state", "payload"])
def test_no_number_or_text_that_others_cannot_read_gets_through(bad, inside, place):
    data = {"x": inside(bad)}
    answer = {**POSITION, "state": data} if place == "state" else happened(payload=data)
    with pytest.raises(GameError, match=r"NaN|2\*\*53|Invalid JSON"):
        _ = play(answer).start(2, SEED)


@given(value=JSON, bad=st.sampled_from([0, *UNREADABLE]))
def test_what_gets_through_passes_the_full_check(value, bad):
    """The host leaves the numbers and the text to the type, so the type must miss nothing."""
    data = {"x": value, "y": hidden([bad], [1])}
    try:
        host = play({**happened(payload=data), "state": data})
        position = host.start(2, SEED)
    except GameError:
        return
    check(position.state, 2)
    check(position.events[0].payload, 2)


@pytest.mark.parametrize(
    "change",
    [
        {"max_bytes": 10**18},
        {"max_steps": -1},
        {"max_step_ms": 0},
        {"max_players": 10**9},
        {"min_players": 0},
        {"min_players": 3},
        {"rules_version": 0},
        {"name": "\x1b[2J"},
        {"config": {"$x": 1}},
        {"config_schema": {"x": "y" * (1 << 20)}},
        {"other": 1},
    ],
)
def test_a_game_cannot_describe_itself_beyond_the_limits(change):
    with pytest.raises(GameError):
        _ = play(about=change)


@pytest.mark.parametrize(
    ("field", "least", "most"),
    [("max_steps", 1, 1_000_000), ("max_step_ms", 1, None), ("max_bytes", 1, 1 << 20)],
)
def test_the_exact_limits_of_a_description_are_allowed(field, least, most):
    for value in (least, most or 10**9):
        assert getattr(play(about={field: value}).description, field) == value
    for value in (least - 1, most and most + 1):
        with pytest.raises(GameError, match=field):
            _ = play(about={field: value})


def test_the_exact_limit_of_an_answer_is_allowed():
    size = len(dump(POSITION))
    assert not play(POSITION, about={"max_bytes": size}).start(2, SEED).over
    with pytest.raises(GameError, match=f"its limit is {size - 1}"):
        _ = play(POSITION, about={"max_bytes": size - 1}).start(2, SEED)


def test_a_game_is_for_every_number_of_players_in_its_range():
    about: dict[str, object] = {"min_players": 1, "max_players": 3}
    for players in (1, 2, 3):
        assert not play(POSITION, about=about).start(players, SEED).over
    for players in (0, 4):
        with pytest.raises(ConfigError, match="for 1 to 3 players"):
            _ = play(POSITION, about=about).start(players, SEED)


def test_nothing_comes_before_the_start():
    with pytest.raises(RuntimeError, match="no match is running"):
        _ = play().step([])


@pytest.mark.parametrize(
    "settings",
    [
        {"$x": 1},
        {"stones": float("nan")},
        {"stones": {1}},
        {"stones": 0},
        {"stonse": 1},
        {"x": {1: 2}},
    ],
)
def test_wrong_settings_are_the_organisers_mistake(settings):
    with pytest.raises(ConfigError):
        _ = connect(TakeStones, settings)


def test_a_match_needs_the_right_number_of_players():
    with pytest.raises(ConfigError, match="for 2 to 2 players"):
        _ = connect(TakeStones).start(3, SEED)


@pytest.mark.parametrize("last", ["position", "stop"])
def test_many_ranks_are_refused_before_the_slow_check(last):
    many = {**RESULT, "scores": [1] * 40_000, "ranks": [1] * 40_000}
    host = play({**END, "outcome": many}) if last == "position" else started(many)
    begin = time.perf_counter()
    with pytest.raises(GameError, match="at most 1000 items"):
        _ = host.start(2, SEED) if last == "position" else host.stop()
    # The slow check would take over a minute.
    assert time.perf_counter() - begin < 5


@pytest.mark.parametrize(
    ("action", "code"),
    [
        ({}, "unknown_kind"),
        ({"kind": 1}, "unknown_kind"),
        ({"kind": "take", "$hidden": 1}, "bad_value"),
        ({"kind": "take", "x": 2**53}, "bad_value"),
        ({"kind": "take", "x": float("inf")}, "bad_value"),
        ({"kind": "take", "x": "\ud800"}, "bad_value"),
        ({"kind": "take", "x": nested(200)}, "bad_value"),
    ],
)
def test_a_bots_bad_action_never_reaches_the_game(action, code):
    host = started(first={**POSITION, "requests": [FREE]})
    found = host.problem(0, action)
    assert found is not None
    assert found.code == code
    assert found.reason.isascii()


def test_the_game_is_asked_only_about_free_actions():
    others = [{"kind": "pass"}, {"kind": "wait"}]
    first = {**POSITION, "requests": [{**FREE, "legal": [*FREE["legal"], *others]}]}
    host = started({"reason": None}, {"reason": "no\n£"}, {"reason": "€" * 999}, END, first=first)
    assert host.problem(0, {"kind": "pass"}) is None
    assert host.problem(0, {"kind": "wait"}) is None
    assert host.problem(0, {"kind": "take"}) is None
    assert host.problem(0, {"kind": "take"}) == Violation("refused", None, r"no\n\u00a3")
    long = host.problem(0, {"kind": "take"})
    assert long is not None
    assert long.reason == r"\u20ac" * 33
    with pytest.raises(ValueError, match="player 1 has no request"):
        _ = host.problem(1, {"kind": "take"})
    # The questions did not end the match.
    assert host.step([Reply(seat=0, action={"kind": "take"})]).over


def test_an_illegal_action_is_never_applied():
    first = asked(legal=[{"kind": "take", "fields": {"n": {"min": 1, "max": 3}}}])
    host = started(END, first=first)
    with pytest.raises(ValueError, match="player 0's action is illegal: n is outside 1 to 3"):
        _ = host.step([Reply(seat=0, action={"kind": "take", "n": 9})])
    # The caller was at fault and not the game, so the match can go on.
    assert host.step([Reply(seat=0, action={"kind": "take", "n": 3})]).over


def test_a_step_asks_about_a_free_action_unless_the_game_accepted_it():
    first = {**POSITION, "requests": [{**FREE, "default": {"kind": "take", "n": 1}}]}
    host = started({"reason": "no"}, {"reason": "no"}, {"reason": None}, END, first=first)
    # In Python, True equals 1.
    for number in (2, True):
        with pytest.raises(ValueError, match="player 0's action is illegal: no"):
            _ = host.step([Reply(seat=0, action={"kind": "take", "n": number})])
    assert host.problem(0, {"kind": "take", "n": 3}) is None
    assert host.step([Reply(seat=0, action={"kind": "take", "n": 3})]).over
    host = started(END, first=first)
    assert host.step([Reply(seat=0, action={"kind": "take", "n": 1})]).over


@pytest.mark.parametrize(
    "answer",
    [b"x", {}, {"reason": 1}, {"reason": ""}, {"reason": "x" * 300_000}, {"reason": False}],
)
def test_after_a_bad_reason_the_match_can_go_on_without_the_action(answer):
    end = ended(forfeits=[0])
    host = started(answer, answer, end, first={**POSITION, "requests": [FREE]})
    with pytest.raises(RefuseError):
        _ = host.problem(0, {"kind": "take"})
    with pytest.raises(RefuseError):  # It was not accepted, so the game is asked again.
        _ = host.step([Reply(seat=0, action={"kind": "take"})])
    assert host.step([OUT]).over


def test_a_lost_game_ends_the_match():
    def exchange(command: bytes) -> bytes:
        call = json.loads(command)["call"]
        if call == "step":
            raise BrokenPipeError
        return dump(ABOUT if call == "describe" else POSITION)

    host = Host(exchange, {})
    _ = host.start(2, SEED)
    with pytest.raises(BrokenPipeError):
        _ = host.step([OUT])
    with pytest.raises(RuntimeError, match="no match is running"):
        _ = host.stop()


@pytest.mark.parametrize(
    ("replies", "message"),
    [
        ([], "one reply for each"),
        ([OUT, OUT], "one reply for each"),
        ([Reply(seat=1, forfeit=True)], "one reply for each"),
        ([Reply(seat=0, fault="crash")], "does not handle faults"),
    ],
)
def test_wrong_replies_are_refused_and_the_match_goes_on(replies, message):
    host = started(ended(forfeits=[0]))
    with pytest.raises(ValueError, match=message):
        _ = host.step(replies)
    assert host.step([OUT]).over


@pytest.mark.parametrize(
    "fields", [{}, {"fault": "crash", "forfeit": True}, {"action": {}, "fault": "x"}]
)
def test_a_reply_is_exactly_one_thing(fields):
    with pytest.raises(ValueError, match="an action, a fault or a forfeit"):
        _ = Reply(seat=0, **fields)


@pytest.mark.parametrize("fields", [{"action": {}}, {"forfeit": True}])
def test_only_a_fault_can_be_busy(fields):
    assert Reply(seat=0, fault="timeout", busy=True).busy
    with pytest.raises(ValueError, match="only a fault"):
        _ = Reply(seat=0, busy=True, **fields)


def test_a_fault_reaches_a_game_that_handles_them():
    seen: list[bytes] = []
    left = [{**ABOUT, "handles_faults": True}, POSITION, END]

    def exchange(command: bytes) -> bytes:
        seen.append(command)
        return dump(left.pop(0))

    host = Host(exchange, {})
    _ = host.start(2, SEED)
    assert host.step([Reply(seat=0, fault="timeout", busy=True)]).over
    assert json.loads(seen[-1])["replies"] == [
        {"seat": 0, "action": None, "fault": "timeout", "forfeit": False, "busy": True}
    ]


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        (POSITION, "who forfeited was asked"),
        (END, "leaves out a player who forfeited"),
        (ended(forfeits=[1]), "leaves out a player who forfeited"),
    ],
)
def test_a_forfeit_cannot_disappear(answer, message):
    with pytest.raises(GameError, match=message):
        _ = started(answer).step([OUT])


def test_a_game_can_add_a_forfeit_of_its_own():
    assert started(ended(forfeits=[0, 1])).step([OUT]).over


def test_a_forfeit_is_remembered_in_later_steps_and_at_the_stop():
    host = started(asked(seat=1), RESULT)
    _ = host.step([OUT])
    with pytest.raises(GameError, match="leaves out a player who forfeited"):
        _ = host.stop()


def test_stop_scores_a_running_match_once():
    host = started(RESULT, POSITION)
    assert host.stop() == Outcome(scores=(1, 0), reason="done")
    for again in (host.stop, lambda: host.step([OUT])):
        with pytest.raises(RuntimeError, match="no match is running"):
            _ = again()


def test_nothing_follows_the_end():
    host = started(POSITION, first=END)
    with pytest.raises(RuntimeError, match="no match is running"):
        _ = host.step([])


def test_the_seed_is_not_in_errors_or_descriptions():
    host = connect(TakeStones)
    position = host.start(2, SEED)
    command = Start(config={}, players=2, seed=SEED.hex, algorithm="a", algorithm_version=1)
    assert SEED.hex not in f"{host.description!r}{position!r}{SEED!r}{command!r}"


def test_plain_data_is_copied_up_to_the_exact_limits():
    numbers = [2**53 - 1, 1 - 2**53, 99, 0.0, 0.5, -1e300]
    assert plain(numbers, "it") == numbers
    for number in (2**53, -(2**53)):
        with pytest.raises(GameError, match="it is a whole number beyond"):
            _ = plain(number, "it")
    for around in (lambda inside: [inside], lambda inside: {"x": inside}):
        deep: object = 1
        for _ in range(64):
            deep = around(deep)
        assert plain(deep, "it") == deep
        with pytest.raises(GameError, match="nested more than 64 deep"):
            _ = plain(around(deep), "it")


def test_the_texts_of_a_game_have_a_limited_length():
    host = started({"reason": "x" * 999}, {"reason": "x"}, first={**POSITION, "requests": [FREE]})
    for length in (200, 1):
        assert host.problem(0, {"kind": "take"}) == Violation("refused", None, "x" * length)
    for length in (1, 200):
        assert Reply(seat=0, fault="x" * length).fault == "x" * length
    for length in (0, 201):
        with pytest.raises(ValidationError):
            _ = Reply(seat=0, fault="x" * length)


def test_an_explanation_names_three_problems_and_the_start_of_a_long_name():
    with pytest.raises(ValidationError) as caught:
        _ = Start.model_validate({})
    assert explain(caught.value).count("Field required") == 3
    with pytest.raises(ValidationError) as caught:
        _ = Step.model_validate({"replies": (), "x" * 99: 1})
    assert explain(caught.value) == f"{'x' * 64}: Extra inputs are not permitted"


CHILD = """
import sys
sys.path.insert(0, sys.argv[1])
from take_stones import TakeStones
from ergodiac.core.local import GameSide
side = GameSide(TakeStones)
for line in sys.stdin.buffer:
    sys.stdout.buffer.write(side.exchange(line) + b"\\n")
    sys.stdout.buffer.flush()
"""


@pytest.mark.parametrize("hash_seed", ["1", "2"])
def test_a_separate_process_gives_the_same_bytes(hash_seed, monkeypatch):
    monkeypatch.setenv("PYTHONHASHSEED", hash_seed)
    folder = str(Path(sys.modules["take_stones"].__file__ or "").parent)
    with subprocess.Popen(
        [sys.executable, "-c", CHILD, folder], stdin=subprocess.PIPE, stdout=subprocess.PIPE
    ) as child:
        there, back = child.stdin, child.stdout
        assert there is not None
        assert back is not None

        def remote(command: bytes) -> bytes:
            _ = there.write(command + b"\n")
            there.flush()
            return back.readline().removesuffix(b"\n")

        here = whole_match(GameSide(TakeStones).exchange)
        assert whole_match(remote) == here
        there.close()
    assert len(here) > 5


def whole_match(exchange) -> list[bytes]:
    sent: list[bytes] = []

    def note(command: bytes) -> bytes:
        sent.append(exchange(command))
        return sent[-1]

    host = Host(note, {"stones": 9})
    position = host.start(2, SEED)
    while not position.over:
        if len(sent) == 5:
            position = host.step([Reply(seat=r.seat, forfeit=True) for r in position.requests])
        else:
            position = host.step([Reply(seat=r.seat, action=r.default) for r in position.requests])
    return sent
