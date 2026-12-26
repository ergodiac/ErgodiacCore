"""The messages between the engine and a bot, and how they are written and read.

Each message is one JSON object on one line. The rules are in `specs/protocol/README.md`.

What a bot sends is untrusted and read strictly, by `decode_reply`. What the engine sends is read
leniently, so that an older bot still works with a newer engine.
"""

import itertools
import json
import math
from typing import Annotated, Literal, Never, cast, final, override

from pydantic import AfterValidator, Field, JsonValue, TypeAdapter, ValidationError

from ergodiac.core.clock import ClockRecord
from ergodiac.core.legal import LegalActions
from ergodiac.core.models import (
    InputModel,
    JsonObject,
    OutputModel,
    PlainObject,
    Seat,
    check_json,
)

__all__ = [
    "MAX_LINE_BYTES",
    "MAX_REPLY_BYTES",
    "MAX_REPLY_DEPTH",
    "MAX_REPLY_VALUES",
    "PROTOCOL",
    "Act",
    "Action",
    "BadMessage",
    "BotMessage",
    "End",
    "EngineMessage",
    "Error",
    "Event",
    "EventItem",
    "GameInfo",
    "Hello",
    "Ready",
    "decode_message",
    "decode_reply",
    "encode",
]

PROTOCOL = 1
MAX_LINE_BYTES = 1024 * 1024
# A bot chooses what is in its replies, so they are kept small enough to read quickly.
MAX_REPLY_BYTES = 64 * 1024
MAX_REPLY_VALUES = 10_000
MAX_REPLY_DEPTH = 32

# JavaScript, and any language that reads JSON numbers as doubles, changes larger integers.
_MAX_INTEGER = 2**53 - 1
_MAX_INTEGER_TEXT = len(str(-_MAX_INTEGER))
_MAX_REASON = 200
_MAX_QUOTED = 64

type Count = Annotated[int, Field(ge=0)]
type ShortText = Annotated[str, Field(max_length=64)]


def _check_kind(action: dict[str, JsonValue]) -> dict[str, JsonValue]:
    if not isinstance(action.get("kind"), str):
        message = "needs a kind, which is a string"
        raise ValueError(message)
    return action


class GameInfo(OutputModel):
    """Which game is being played.

    Attributes:
        name: The game's name.
        version: The version of the game's code.
        rules_version: The version of the rules, which goes up when they change.
    """

    name: str
    version: str
    rules_version: Annotated[int, Field(ge=1)]


class Hello(OutputModel):
    """The first message of a match. The bot answers with `Ready`.

    Attributes:
        type: The name of the message.
        protocol: The version of the protocol.
        match_id: The match's identifier.
        game: Which game is being played.
        seat: This bot's player number, from 0.
        players: The number of players.
        seed: This bot's own seed, for its random choices.
        config: The game's settings.
        clock: The time limits.
        observation: `complete` if each request repeats everything the player may know. `recent` if
            the engine also sends what happened in the game since the player's last request.
            Notices from the engine itself come either way.
        paused: Whether the bot is stopped while it is not being asked, or None if the engine did
            not say.
        max_steps: Play stops after this many steps, and the position is scored as it stands.
        higher_score_wins: Whether a higher score is better.
    """

    type: Literal["hello"] = "hello"
    protocol: int
    match_id: str
    game: GameInfo
    seat: Seat
    players: Annotated[int, Field(ge=1)]
    seed: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$", repr=False)]
    config: JsonObject
    clock: ClockRecord
    observation: Annotated[str, Field(examples=["complete", "recent"])]
    paused: bool | None = None
    max_steps: Annotated[int, Field(ge=1)] | None = None
    higher_score_wins: bool | None = None


class Act(OutputModel):
    """A request for an action. The bot answers with `Action`.

    Attributes:
        type: The name of the message.
        id: The request's number, counted for this bot alone. The reply repeats it.
        step: The step of the match. Requests in the same step are answered at the same time.
        phase: The game's name for this part of the turn.
        observation: What the player sees.
        legal: The actions that are legal now.
        default: A legal action that the game takes as a safe choice, or None if it names none.
        time_ms: The allowance for this move.
        bank_ms: What is left of the extra time for the match, rounded down.
    """

    type: Literal["act"] = "act"
    id: Count
    step: Count
    phase: str
    observation: JsonObject
    legal: LegalActions
    default: JsonObject | None = None
    time_ms: Count
    bank_ms: Count


class EventItem(OutputModel):
    """One thing that happened.

    Attributes:
        kind: What happened. Kinds that start with `ergodiac.` come from the engine, others from
            the game.
        payload: The details.
    """

    kind: str
    payload: JsonObject


class Event(OutputModel):
    """What happened since the player's last request. The bot does not answer.

    Attributes:
        type: The name of the message.
        events: What happened, in order.
    """

    type: Literal["event"] = "event"
    events: tuple[EventItem, ...]


class End(OutputModel):
    """The last message of a match. The bot exits.

    Attributes:
        type: The name of the message.
        score: This player's score.
        rank: This player's rank, where 1 is best, or None if the game gives no ranks.
        reason: Why the match ended.
        forfeited: Whether this player forfeited.
    """

    type: Literal["end"] = "end"
    score: float
    rank: Annotated[int, Field(ge=1)] | None
    reason: str
    forfeited: bool


class Ready(InputModel):
    """The answer to `Hello`.

    The text is untrusted. Escape control characters before you log it.

    Attributes:
        type: The name of the message.
        name: The bot's name, for logs, or None if it was not given.
        sdk: The library that the bot uses, such as `python/1.2.0`, or None if it was not given.
    """

    type: Literal["ready"] = "ready"
    name: ShortText | None = None
    sdk: ShortText | None = None


class Action(InputModel):
    """The answer to `Act`.

    Attributes:
        type: The name of the message.
        id: The number of the request that this answers.
        action: The action: a `kind`, and the fields that the request listed for it. Keys that
            start with `$` are reserved.
    """

    type: Literal["action"] = "action"
    id: Count
    action: Annotated[
        PlainObject, AfterValidator(_check_kind), Field(json_schema_extra={"required": ["kind"]})
    ]


class Error(InputModel):
    """The bot failed, on one request or altogether.

    With an `id`, the bot has no action for that request and goes on. Without one it cannot go on,
    and the engine treats this as a crash.

    The text is untrusted. Escape control characters before you log it.

    Attributes:
        type: The name of the message.
        id: The number of the request that this answers, or None if the bot cannot go on.
        message: What went wrong.
    """

    type: Literal["error"] = "error"
    id: Count | None = None
    message: Annotated[str, Field(max_length=1000)]


type EngineMessage = Annotated[Hello | Act | Event | End, Field(discriminator="type")]
type BotMessage = Annotated[Ready | Action | Error, Field(discriminator="type")]

_ENGINE: TypeAdapter[Hello | Act | Event | End] = TypeAdapter(EngineMessage)
_BOT: TypeAdapter[Ready | Action | Error] = TypeAdapter(BotMessage)


@final
class BadMessage(Exception):  # noqa: N818  # reason: the name says what it is, and `Error` is a message
    """A line that is not a valid message.

    Attributes:
        code: What is wrong, from the list in `specs/protocol/README.md`.
        reason: An explanation for the bot's author. It is printable ASCII, cut to 200 characters,
            and uses nothing but the line itself.
    """

    def __init__(self, code: str, reason: str) -> None:
        reason = reason[:_MAX_REASON]
        super().__init__(code, reason)
        self.code = code
        self.reason = reason

    @override
    def __str__(self) -> str:
        return f"{self.code}: {self.reason}"


def encode(
    message: Hello | Act | Event | End | Ready | Action | Error,
    *,
    max_bytes: int = MAX_LINE_BYTES,
) -> bytes:
    r"""Write a message as one line.

    The line is ASCII, with other characters written as `\u` escapes, so a bot that reads its input
    in the wrong encoding still works. Optional fields that were not set are left out.

    Args:
        message: The message.
        max_bytes: The longest line allowed, with its newline.

    Returns:
        The line, ending in a newline.

    Raises:
        ValueError: If the line would be too long, or the message holds data that other languages
            cannot read, such as infinity or an integer beyond 2**53 - 1. Also if it holds a marker
            for a hidden value, which must be masked before it is sent.
    """
    # `type` is a default, so it counts as not set.
    data = {"type": message.type, **message.model_dump(mode="json", exclude_unset=True)}
    # The models check this too, but the objects inside them can be changed later.
    text = json.dumps(check_json(data), separators=(",", ":"), allow_nan=False)
    # A quotation mark inside a string is escaped, so this can only be a key.
    if '"$hidden":' in text:
        error = "the message holds a hidden value"
        raise ValueError(error)
    line = text.encode() + b"\n"
    if len(line) > max_bytes:
        error = f"the message has {len(line)} bytes, which is more than {max_bytes}"
        raise ValueError(error)
    return line


def decode_reply(line: bytes, *, max_bytes: int = MAX_REPLY_BYTES) -> Ready | Action | Error:
    """Read a line from a bot. The line is untrusted.

    Args:
        line: The line, with or without its newline.
        max_bytes: The longest line allowed.

    Returns:
        The message.

    Raises:
        BadMessage: If the line is anything but one valid message.
    """
    if len(line) > max_bytes:
        raise BadMessage("too_long", f"the line has more than {max_bytes} bytes")
    # Many small values are slow to read, so they are counted before any is read. Commas and
    # brackets inside text count too.
    if sum(map(line.count, (b",", b"[", b"{"))) > MAX_REPLY_VALUES:
        reason = f"the line has more than {MAX_REPLY_VALUES} values, counted by , [ and {{"
        raise BadMessage("too_long", reason)
    data = _parse(line)
    _check_data(data)
    if not isinstance(data, dict):
        raise BadMessage("not_a_message", "the line is not a JSON object")
    try:
        return _BOT.validate_python(data)
    except ValidationError as error:
        raise _explain(error) from None


def decode_message(line: bytes) -> Hello | Act | Event | End | None:
    """Read a line from the engine, ignoring anything unknown.

    Args:
        line: The line, with or without its newline.

    Returns:
        The message, or None if its `type` is unknown.

    Raises:
        BadMessage: If the line is not a message.
    """
    try:
        return _ENGINE.validate_json(line, extra="ignore")
    except ValidationError as error:
        if error.errors()[0]["type"] == "union_tag_invalid":
            return None
        raise _explain(error) from None


def _parse(line: bytes) -> JsonValue:
    try:
        text = line.decode()
    except UnicodeDecodeError as error:
        reason = f"byte {error.start + 1} of the line is not UTF-8"
        raise BadMessage("not_utf8", reason) from None
    try:
        return cast(
            "JsonValue",
            json.loads(
                text,
                object_pairs_hook=_object,
                parse_int=_integer,
                parse_float=_decimal,
                parse_constant=_constant,
            ),
        )
    except json.JSONDecodeError as error:
        reason = f"the line is not one JSON value: see character {error.pos + 1}"
        raise BadMessage("not_json", reason) from None
    except RecursionError:
        raise _too_deep() from None


def _object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    # Parsers disagree about which of two equal keys wins, so neither does.
    data = dict(pairs)
    if len(data) < len(pairs):
        seen: set[str] = set()
        for key, _ in pairs:
            if key in seen:
                raise BadMessage("duplicate_key", f"an object has the key {_quoted(key)} twice")
            seen.add(key)
    return data


def _integer(text: str) -> int:
    # The length comes first: Python refuses to convert thousands of digits.
    if len(text) > _MAX_INTEGER_TEXT or abs(value := int(text)) > _MAX_INTEGER:
        reason = f"an integer is outside -{_MAX_INTEGER} to {_MAX_INTEGER}"
        raise BadMessage("bad_number", reason)
    return value


def _decimal(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise BadMessage("bad_number", "a number is too large")
    return value


def _constant(text: str) -> Never:
    raise BadMessage("bad_number", f"{text} is not a JSON number")


def _check_data(data: JsonValue) -> None:
    # One pass for each level of nesting, so that deep data cannot exhaust the stack.
    level = [data]
    for depth in itertools.count():
        inner: list[JsonValue] = []
        nested = False
        for value in level:
            if isinstance(value, str):
                _check_text(value)
            elif isinstance(value, dict):
                nested = True
                inner.extend(value)
                inner.extend(value.values())
            elif isinstance(value, list):
                nested = True
                inner.extend(value)
        if not nested:
            return
        if depth == MAX_REPLY_DEPTH:
            raise _too_deep()
        level = inner


def _check_text(text: str) -> None:
    try:
        _ = text.encode()
    except UnicodeEncodeError:
        # `"\ud800"` is half of a character. It is valid JSON, but cannot be written as UTF-8.
        raise BadMessage("bad_text", "a string has half of a surrogate pair") from None


def _too_deep() -> BadMessage:
    reason = f"lists and objects are nested more than {MAX_REPLY_DEPTH} deep"
    return BadMessage("too_deep", reason)


def _quoted(name: str) -> str:
    # Escapes can make a character twelve times longer, so the limit is on the escaped text.
    name = name[:_MAX_QUOTED]
    while len(quoted := json.dumps(name)) > _MAX_QUOTED:
        name = name[:-1]
    return quoted


def _explain(error: ValidationError) -> BadMessage:
    # Pydantic's messages for these models do not repeat the bot's data, except an unknown `type`.
    first = error.errors(include_url=False, include_context=False, include_input=False)[0]
    kind = first["type"]
    if kind == "json_invalid":
        return BadMessage("not_json", "the line is not one JSON value")
    if kind == "union_tag_invalid":
        return BadMessage("not_a_message", "type is not one of: ready, action, error")
    if kind == "union_tag_not_found":
        return BadMessage("not_a_message", "the message has no type")
    # The first part of the location is the message's own type.
    where = ".".join(str(part) for part in first["loc"][1:])
    problem = first["msg"].removeprefix("Value error, ")
    reason = f"{_quoted(where)}: {problem}" if where else problem
    return BadMessage("not_a_message", reason)
