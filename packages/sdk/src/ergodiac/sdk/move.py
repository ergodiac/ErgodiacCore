"""Turns what `act` returned into data that can be sent, or explains why it cannot."""

import math
from operator import index
from typing import Any, Final, SupportsIndex, cast

__all__ = ["MoveError", "clean_move"]

# The protocol allows no larger integers, because many languages would change them.
_MAX_INTEGER: Final = 2**53 - 1
# The protocol allows 32 levels, and the message around the move is the first.
_MAX_DEPTH: Final = 31


class MoveError(Exception):
    """What `act` returned is not a move. The text explains it to the bot's author."""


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
        message = f'act() returned {_name(move)}. A move is a dict, such as {{"kind": "pass"}}'
        raise MoveError(message)
    cleaned = _clean(cast("object", move), "move", 1)
    if not isinstance(cleaned.get("kind"), str):
        message = 'the move needs a "kind", such as {"kind": "pass"}'
        raise MoveError(message)
    return cleaned


def _name(value: object) -> str:
    name = type(value).__name__
    return f"{'an' if name[0].lower() in 'aeio' else 'a'} {name}"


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
    message = f"{place} is {_name(cast('object', value))}, which cannot be sent.{advice}"
    raise MoveError(message)


def _dict(value: dict[object, object], place: str, depth: int) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for key, item in value.items():
        if not isinstance(key, str):
            message = f"{place} has the key {key!r}, which is not text"
            raise MoveError(message)
        cleaned[_text(key, place)] = _clean(item, f'{place}["{key}"]', depth + 1)
    return cleaned


def _text(value: str, place: str) -> str:
    try:
        _ = value.encode()
    except UnicodeEncodeError:
        message = f"{place} has half of a surrogate pair, which is not a character"
        raise MoveError(message) from None
    return value


def _number(value: float, place: str) -> int | float:
    if not math.isfinite(value):
        message = f"{place} is {value}, which cannot be sent"
        raise MoveError(message)
    if isinstance(value, int) or (value.is_integer() and abs(value) <= _MAX_INTEGER):
        value = int(value)
        if abs(value) > _MAX_INTEGER:
            message = f"{place} is outside -{_MAX_INTEGER} to {_MAX_INTEGER}"
            raise MoveError(message)
    return value
