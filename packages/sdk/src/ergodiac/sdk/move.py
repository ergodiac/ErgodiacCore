"""Turns what `act` returned into data that can be sent, or explains why it cannot."""

import json
import math
from operator import index
from typing import Any, Final, SupportsIndex, cast

from ergodiac.sdk.errors import MoveError, describe

__all__ = ["action_line", "clean_move", "fits"]

# The protocol allows no larger integers, because many languages would change them.
_MAX_INTEGER: Final = 2**53 - 1
# The protocol allows 32 levels, and the message around the move is the first.
_MAX_DEPTH: Final = 31
# The longest line that the engine reads, with its end, and the most `,`, `[` and `{` in it.
_MAX_BYTES: Final = 65_536
_MAX_VALUES: Final = 10_000
_LARGEST_ID: Final = _MAX_INTEGER


def _line(number: int, move: dict[str, Any]) -> bytes:
    message = {"type": "action", "id": number, "action": move}
    return json.dumps(message, separators=(",", ":"), allow_nan=False).encode() + b"\n"


def _values(line: bytes) -> int:
    return sum(map(line.count, (b",", b"[", b"{")))


def fits(move: dict[str, Any]) -> bool:
    """Say whether a move is short enough for the engine, whatever the number of its request."""
    line = _line(_LARGEST_ID, move)
    return len(line) <= _MAX_BYTES and _values(line) <= _MAX_VALUES


def action_line(number: int, move: object) -> bytes:
    """Write the answer to a request.

    The engine would refuse a longer line, and still wait for an answer until the time is up.

    Args:
        number: The number of the request.
        move: What `act` returned.

    Returns:
        The line.

    Raises:
        MoveError: If the move cannot be sent.
    """
    line = _line(number, clean_move(move))
    if len(line) > _MAX_BYTES:
        message = f"the move is too long: {len(line)} bytes, and {_MAX_BYTES} are allowed"
        raise MoveError(message)
    if (values := _values(line)) > _MAX_VALUES:
        message = f"the move has too many values: {values}, and {_MAX_VALUES} are allowed"
        raise MoveError(message)
    return line


def clean_move(move: object) -> dict[str, Any]:
    """Prepare a move for sending. Whether it is legal is for the engine to say.

    Tuples become lists, and whole decimals such as `2.0` become integers. Numbers and arrays of
    NumPy and similar packages become ordinary ones.

    Args:
        move: What `act` returned.

    Returns:
        The move, in types that JSON knows.

    Raises:
        MoveError: If it cannot be sent.
    """
    if move is None:
        message = "act() returned None. Is a `return` missing?"
        raise MoveError(message)
    if not isinstance(move, dict):
        message = f'act() returned {describe(move)}. A move is a dict, such as {{"kind": "pass"}}'
        raise MoveError(message)
    cleaned = _clean(cast("object", move), "move", 1)
    if not isinstance(cleaned.get("kind"), str):
        message = 'the move needs a "kind", such as {"kind": "pass"}'
        raise MoveError(message)
    return cleaned


def _clean(value: object, place: str, depth: int) -> Any:  # noqa: ANN401  # reason: any JSON value
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, str):
        return _text(value, place)
    if isinstance(value, int | float):
        return _number(value, place)
    return _compound(value, place, depth)


def _compound(value: object, place: str, depth: int) -> Any:  # noqa: ANN401  # reason: any JSON value
    if depth > _MAX_DEPTH:
        message = f"the move has lists or dicts more than {_MAX_DEPTH} deep"
        raise MoveError(message)
    if isinstance(value, dict):
        return _dict(cast("dict[object, object]", value), place, depth)
    if isinstance(value, list | tuple):
        items = cast("list[object]", value)
        return [_clean(item, f"{place}[{i}]", depth + 1) for i, item in enumerate(items)]
    # NumPy, PyTorch and others have this method. It gives a list, or a number for a single one.
    to_list = getattr(value, "tolist", None)
    if callable(to_list):
        return _clean(to_list(), place, depth + 1)
    if isinstance(value, SupportsIndex):
        return _number(index(value), place)
    advice = " Use a list." if isinstance(value, set | frozenset) else ""
    message = f"{place} is {describe(cast('object', value))}, which cannot be sent.{advice}"
    raise MoveError(message)


def _dict(value: dict[object, object], place: str, depth: int) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for key, item in value.items():
        if not isinstance(key, str):
            message = f"{place} has the key {key!r}, which is not text"
            raise MoveError(message)
        name = _text(key, place)
        if name.startswith("$"):
            message = f'{place} has the key "{name}". Keys that start with $ are reserved'
            raise MoveError(message)
        cleaned[name] = _clean(item, f'{place}["{name}"]', depth + 1)
    return cleaned


def _text(value: str, place: str) -> str:
    try:
        _ = value.encode()
    except UnicodeEncodeError:
        message = f"{place} has half of a surrogate pair, which is not a character"
        raise MoveError(message) from None
    return str.__str__(value)  # Ordinary text, also if the value is of a class of its own.


def _number(value: float, place: str) -> int | float:
    if not isinstance(value, int) and not math.isfinite(value):
        message = f"{place} is {value}, which cannot be sent"
        raise MoveError(message)
    if isinstance(value, int) or (value.is_integer() and abs(value) <= _MAX_INTEGER):
        value = int(value)
        if abs(value) > _MAX_INTEGER:
            message = f"{place} is outside -{_MAX_INTEGER} to {_MAX_INTEGER}"
            raise MoveError(message)
    return value
