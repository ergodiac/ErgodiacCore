"""The bot protocol: messages, the strict reader and the lenient one."""

import json
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from ergodiac.core.clock import ClockRecord
from ergodiac.core.legal import Items, LegalAction, Number, Option
from ergodiac.core.messages import (
    MAX_LINE_BYTES,
    MAX_REPLY_BYTES,
    MAX_REPLY_DEPTH,
    MAX_REPLY_VALUES,
    PROTOCOL,
    Act,
    Action,
    BadMessage,
    End,
    Error,
    Event,
    EventItem,
    GameInfo,
    Hello,
    Ready,
    decode_message,
    decode_reply,
    encode,
)

SPEC = Path(__file__).parents[2] / "specs" / "protocol"
EXAMPLE = [
    json.loads(line) for line in (SPEC / "example.jsonl").read_text(encoding="utf-8").splitlines()
]

HELLO = Hello(
    protocol=PROTOCOL,
    match_id="m1",
    game=GameInfo(name="high_bid", version="0.1.0", rules_version=1),
    seat=1,
    players=2,
    seed="0f" * 32,
    config={"rounds": 3, "note": None},
    clock=ClockRecord(handshake_ms=5000, per_move_ms=200, bank_ms=0),
    observation="recent",
)
ACT = Act(
    id=1,
    step=0,
    phase="bid",
    observation={"hand": [1, 2], "name": "Zoë \n 🂡", "top": None},
    legal=(
        LegalAction(kind="pass"),
        LegalAction(
            kind="bid",
            fields={
                "amount": Number(min=0, max=5),
                "card": Option(options=(1, [2, 3])),
                "order": Items(items=(1, 2), max_items=2),
            },
        ),
    ),
    time_ms=200,
    bank_ms=0,
)
FROM_ENGINE = [
    HELLO,
    ACT,
    Event(events=(EventItem(kind="revealed", payload={"bids": [1, 2]}),)),
    End(score=-1.5, rank=None, reason="turn_limit", forfeited=False),
    End(score=3, rank=1, reason="turn_limit", forfeited=True),
]
FROM_BOT = [
    Ready(),
    Ready(name="careful", sdk="python/0.1.0"),
    Action(id=3, action={"kind": "bid", "amount": 2, "card": None}),
    Error(message="no more ideas"),
    Error(id=3, message="IndexError: list index out of range"),
]


def name_of(message):
    return message.type


@pytest.mark.parametrize("message", FROM_ENGINE, ids=name_of)
def test_engine_messages_round_trip(message):
    assert decode_message(encode(message)) == message


@pytest.mark.parametrize("message", FROM_BOT, ids=name_of)
def test_bot_messages_round_trip(message):
    assert decode_reply(encode(message)) == message


@pytest.mark.parametrize("message", [*FROM_ENGINE, *FROM_BOT], ids=name_of)
def test_a_message_is_one_ascii_line(message):
    line = encode(message)
    assert line.isascii()
    assert line.endswith(b"\n")
    assert line.count(b"\n") == 1


def test_fields_that_were_not_set_are_left_out():
    assert encode(Ready()) == b'{"type":"ready"}\n'
    assert json.loads(encode(ACT))["legal"][0] == {"kind": "pass"}


def test_null_is_kept_where_it_means_something():
    assert json.loads(encode(FROM_ENGINE[3]))["rank"] is None
    assert json.loads(encode(ACT))["observation"]["top"] is None


def test_infinity_is_never_sent():
    with pytest.raises(ValidationError, match="finite"):
        EventItem(kind="a", payload={"x": float("inf")})
    item = EventItem(kind="a", payload={})
    item.payload["x"] = float("inf")
    with pytest.raises(ValueError, match="JSON"):
        encode(Event(events=(item,)))


def test_the_seed_is_not_in_the_repr():
    assert HELLO.seed not in repr(HELLO)


def test_the_example_is_a_whole_match():
    messages = []
    for entry in EXAMPLE:
        assert entry.keys() == {"from", "message"}
        read = decode_message if entry["from"] == "engine" else decode_reply
        message = read(json.dumps(entry["message"]).encode())
        assert message is not None
        assert json.loads(encode(message)) == entry["message"]
        messages.append(message)
    assert {message.type for message in messages} == {
        "hello",
        "ready",
        "event",
        "act",
        "action",
        "end",
    }
    assert [messages[0].type, messages[1].type, messages[-1].type] == ["hello", "ready", "end"]
    asked = [message.id for message in messages if isinstance(message, Act)]
    answered = [message.id for message in messages if isinstance(message, Action)]
    assert asked == answered == sorted(set(asked))


def test_the_examples_in_the_specification_are_valid():
    blocks = (SPEC / "README.md").read_text(encoding="utf-8").split("```json\n")[1:]
    lines = [block.split("\n```")[0].encode() for block in blocks]
    types = {json.loads(line)["type"] for line in lines}
    assert types == {message.type for message in [*FROM_ENGINE, *FROM_BOT]}
    for line in lines:
        from_bot = json.loads(line)["type"] in {"ready", "action", "error"}
        message = decode_reply(line) if from_bot else decode_message(line)
        assert message is not None
        assert encode(message) == line + b"\n"


def test_a_bot_ignores_what_it_does_not_know():
    data = json.loads(encode(HELLO))
    data["later"] = 1
    data["game"]["later"] = 1
    data["clock"]["later"] = 1
    assert decode_message(json.dumps(data).encode()) == HELLO
    data = json.loads(encode(ACT))
    data["legal"][1]["later"] = 1
    data["legal"][1]["fields"]["amount"]["later"] = 1
    assert decode_message(json.dumps(data).encode()) == ACT
    assert decode_message(b'{"type":"later","x":1}') is None


@pytest.mark.parametrize(
    "line", [b"", b"[]", b"{}", b"\xff", b'{"type":"end"}', b'{"type":"act","legal":[]}']
)
def test_the_lenient_reader_still_refuses_nonsense(line):
    with pytest.raises(BadMessage):
        decode_message(line)


@pytest.mark.parametrize("ending", [b"", b"\n", b"\r\n"])
def test_line_endings(ending):
    assert decode_reply(b'{"type":"ready"}' + ending) == Ready()


def action(value: bytes) -> bytes:
    return b'{"type":"action","id":1,"action":{"kind":"a","x":' + value + b"}}"


@pytest.mark.parametrize(
    ("line", "code", "reason"),
    [
        (b" " * (MAX_REPLY_BYTES + 1), "too_long", "more than 65536 bytes"),
        (b"[" * 500_000, "too_long", "more than 65536 bytes"),
        (action(b"[" + b"[]," * 5000 + b"0]"), "too_long", "more than 10000 values"),
        (action(b"[" + b"0," * 10_000 + b"0]"), "too_long", "more than 10000 values"),
        (action(b"[" + b"{}," * 5000 + b"0]"), "too_long", "more than 10000 values"),
        (b'{"type":"\xff"}', "not_utf8", "byte 10 "),
        (b"\xed\xa0\x80", "not_utf8", "byte 1 "),
        (b"", "not_json", "character 1"),
        (b"hello", "not_json", "character 1"),
        (b'\xef\xbb\xbf{"type":"ready"}', "not_json", "character 1"),
        (b"{'type':'ready'}", "not_json", "character 2"),
        (b'{"type":"ready"}{"type":"ready"}', "not_json", "character 17"),
        (b'{"type":"ready","type":"ready"}', "duplicate_key", '"type" twice'),
        (action(b'{"x":1,"y":1,"y":1}'), "duplicate_key", '"y" twice'),
        (action(b"NaN"), "bad_number", "NaN"),
        (action(b"-Infinity"), "bad_number", "-Infinity"),
        (action(b"1e999"), "bad_number", "too large"),
        (action(b"9007199254740992"), "bad_number", "outside"),
        (action(b"-9007199254740992"), "bad_number", "outside"),
        (action(b"9" * 5000), "bad_number", "outside"),
        (action(b'"\\ud800"'), "bad_text", "surrogate"),
        (action(b'{"\\udfff":1}'), "bad_text", "surrogate"),
        (action(b"[" * 100 + b"]" * 100), "too_deep", "32 deep"),
        (b"null", "not_a_message", "not a JSON object"),
        (b'[{"type":"ready"}]', "not_a_message", "not a JSON object"),
        (b"{}", "not_a_message", "no type"),
        (b'{"type":"act"}', "not_a_message", "type is not one of"),
        (b'{"type":["ready"]}', "not_a_message", "type is not one of"),
        (b'{"type":"ready","nmae":"x"}', "not_a_message", '"nmae"'),
        (b'{"type":"ready","name":1}', "not_a_message", '"name"'),
        (b'{"type":"action","id":1}', "not_a_message", '"action"'),
        (b'{"type":"action","id":"1","action":{"kind":"a"}}', "not_a_message", '"id"'),
        (b'{"type":"action","id":true,"action":{"kind":"a"}}', "not_a_message", '"id"'),
        (b'{"type":"action","id":1.0,"action":{"kind":"a"}}', "not_a_message", '"id"'),
        (b'{"type":"action","id":-1,"action":{"kind":"a"}}', "not_a_message", '"id"'),
        (b'{"type":"action","id":1,"action":[]}', "not_a_message", '"action"'),
        (b'{"type":"action","id":1,"action":{}}', "not_a_message", "needs a kind"),
        (b'{"type":"action","id":1,"action":{"kind":1}}', "not_a_message", "needs a kind"),
        (action(b'[{"$hidden":1}]'), "not_a_message", "reserved"),
        (b'{"type":"error"}', "not_a_message", '"message"'),
    ],
    ids=lambda value: None if isinstance(value, bytes) else str(value),
)
def test_bad_lines(line, code, reason):
    with pytest.raises(BadMessage) as caught:
        decode_reply(line)
    assert caught.value.code == code
    assert reason in caught.value.reason
    assert str(caught.value) == f"{code}: {caught.value.reason}"


@pytest.mark.parametrize("start", [b"[", b'{"a":'])
def test_deep_line_that_never_closes(start):
    # Both codes apply. Which one Python finds first depends on its version.
    with pytest.raises(BadMessage) as caught:
        decode_reply(start * MAX_REPLY_VALUES)
    assert caught.value.code in {"too_deep", "not_json"}


def test_the_longest_line_and_the_deepest_data():
    line = encode(Ready())
    assert decode_reply(line, max_bytes=len(line)) == Ready()
    with pytest.raises(BadMessage, match="too_long"):
        decode_reply(line, max_bytes=len(line) - 1)
    # The message and its action are the first two levels.
    depth = MAX_REPLY_DEPTH - 2
    assert decode_reply(action(b"[" * depth + b"]" * depth))
    with pytest.raises(BadMessage, match="too_deep"):
        decode_reply(action(b"[" * (depth + 1) + b"]" * (depth + 1)))


def test_a_reason_is_short_and_printable():
    key = "\x1b[2J\u202e" + "k" * 10_000
    lines = [{"type": "ready", key: 1}, {"type": key}, {"type": "error", "message": key}]
    texts = [json.dumps(line) for line in lines]
    texts.append(f"{{{json.dumps(key)}:1,{json.dumps(key)}:1}}")
    for text in texts:
        with pytest.raises(BadMessage) as caught:
            decode_reply(text.encode())
        assert len(caught.value.reason) <= 200
        assert caught.value.reason.isascii()
        assert caught.value.reason.isprintable()


def test_a_long_key_does_not_hide_the_explanation():
    key = "\N{GRINNING FACE}" * 64
    with pytest.raises(BadMessage, match="not permitted") as caught:
        decode_reply(json.dumps({"type": "ready", key: 1}).encode())
    assert f'"{r"\ud83d\ude00" * 5}"' in caught.value.reason


def test_a_reason_is_cut_to_200_characters():
    assert BadMessage("not_json", "x" * 200).reason == "x" * 200
    assert BadMessage("not_json", "x" * 201).reason == "x" * 200


def test_the_most_values():
    # The message has 5 commas and brackets of its own, and the list has 1.
    zeros = MAX_REPLY_VALUES - 6
    assert decode_reply(action(b"[" + b"0," * zeros + b"0]"))
    with pytest.raises(BadMessage, match="too_long"):
        decode_reply(action(b"[" + b"0," * (zeros + 1) + b"0]"))


@pytest.mark.parametrize("number", [2**53 - 1, -(2**53) + 1])
def test_the_largest_integers(number):
    message = Action(id=1, action={"kind": "a", "x": number})
    assert decode_reply(encode(message)) == message


@pytest.mark.parametrize("value", [2**53, -(2**53), "\ud800", {"\ud800": 1}, float("nan")])
def test_data_that_others_cannot_read_is_refused(value):
    with pytest.raises(ValidationError):
        EventItem(kind="a", payload={"x": [value]})
    with pytest.raises(ValidationError):
        Action(id=1, action={"kind": "a", "x": [value]})


@pytest.mark.parametrize("value", [2**53, -(2**53), "\ud800", float("nan")])
def test_data_that_was_changed_later_is_checked_again(value):
    item = EventItem(kind="a", payload={})
    item.payload["x"] = [value]
    with pytest.raises(ValueError, match=r"JSON|integers|surrogate"):
        encode(Event(events=(item,)))


def test_reserved_keys_are_only_for_the_engine():
    with pytest.raises(ValidationError, match="reserved"):
        Action(id=1, action={"kind": "a", "x": {"$hidden": 1}})
    item = EventItem(kind="a", payload={"$redacted": True, "text": '{"$hidden":1}'})
    assert encode(Event(events=(item,)))


@pytest.mark.parametrize("payload", [{"$hidden": 1}, {"a": [{"b": {"$hidden": None}}]}])
def test_a_hidden_value_is_never_sent(payload):
    with pytest.raises(ValueError, match="holds a hidden value"):
        encode(Event(events=(EventItem(kind="a", payload=payload),)))


def test_the_longest_line_that_is_sent():
    line = encode(ACT)
    assert encode(ACT, max_bytes=len(line)) == line
    with pytest.raises(ValueError, match="more than"):
        encode(ACT, max_bytes=len(line) - 1)
    item = EventItem(kind="a", payload={"x": "x" * MAX_LINE_BYTES})
    with pytest.raises(ValueError, match="more than 1048576"):
        encode(Event(events=(item,)))


def test_a_request_names_the_default_action_if_there_is_one():
    assert "default" not in json.loads(encode(ACT))
    message = ACT.model_copy(update={"default": {"kind": "pass"}})
    assert json.loads(encode(message))["default"] == {"kind": "pass"}
    assert decode_message(encode(message)) == message


def test_an_error_can_name_a_request():
    assert decode_reply(b'{"type":"error","id":7,"message":"x"}') == Error(id=7, message="x")
    for line in (b'{"type":"error","message":"x"}', b'{"type":"error","id":null,"message":"x"}'):
        message = decode_reply(line)
        assert isinstance(message, Error)
        assert message.id is None
    with pytest.raises(BadMessage, match='"id"'):
        decode_reply(b'{"type":"error","id":"7","message":"x"}')


def test_null_means_not_given():
    message = decode_reply(b'{"type":"ready","name":null,"sdk":null}')
    assert message == Ready()


def reads_or_refuses(line: bytes) -> None:
    for read in (decode_reply, decode_message):
        reason = "read"
        try:
            message = read(line)
        except BadMessage as error:
            reason = error.reason
        else:
            assert message is None or read(encode(message)) == message
        assert reason.isprintable()
        assert 0 < len(reason) <= 200


json_values = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats() | st.text(st.characters(), max_size=5),
    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=5), inner),
    max_leaves=10,
)
almost_messages = st.fixed_dictionaries(
    {"type": st.sampled_from(["ready", "action", "error", "event", "end", "x"])},
    optional={
        "id": st.integers(-1, 5) | json_values,
        "action": st.fixed_dictionaries({"kind": st.text(max_size=3)}, optional={"x": json_values})
        | json_values,
        "message": json_values,
        "name": st.text(max_size=70),
        "events": json_values,
    },
)


@given(st.binary())
def test_any_bytes_are_read_or_refused(line):
    reads_or_refuses(line)


@given(json_values | almost_messages, st.booleans())
def test_any_json_is_read_or_refused(value, ascii_only):
    text = json.dumps(value, ensure_ascii=ascii_only)
    reads_or_refuses(text.encode("utf-8", "surrogatepass"))


plain_keys = st.text(max_size=5).filter(lambda key: not key.startswith("$"))
actions = st.dictionaries(
    plain_keys,
    st.recursive(
        st.none()
        | st.booleans()
        | st.integers(-(2**53) + 1, 2**53 - 1)
        | st.floats(allow_nan=False, allow_infinity=False)
        | st.text(),
        lambda inner: st.lists(inner, max_size=3) | st.dictionaries(plain_keys, inner),
        max_leaves=10,
    ),
)


@given(st.integers(0, 2**53 - 1), actions, st.text(max_size=5))
def test_every_plain_action_survives(number, fields, kind):
    message = Action(id=number, action={**fields, "kind": kind})
    assert decode_reply(encode(message)) == message


def test_a_bot_accepts_a_timing_mode_added_later():
    data = json.loads(encode(HELLO))
    data["clock"]["mode"] = "sundial"
    message = decode_message(json.dumps(data).encode())
    assert isinstance(message, Hello)
    assert message.clock.mode == "sundial"
