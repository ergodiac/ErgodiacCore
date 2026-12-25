"""Values in a game's state that not everyone may see.

A game wraps such a value in a marker, which lists the seats that know it. The rules, for writing a
viewer in any language, are in `specs/replay/hidden-values.md`.

The state comes from a game, which may be faulty or hostile. Anything that is not exactly a marker
or plain JSON is therefore an error, and the error never quotes the data.
"""

from collections.abc import Callable, Iterable
from typing import cast

from pydantic import JsonValue

from ergodiac.core.models import Seat, check_json

__all__ = ["MAX_DEPTH", "JsonObject", "check", "check_markers", "hidden", "mask", "reveal"]

type JsonObject = dict[str, JsonValue]

MAX_DEPTH = 64
"""How many lists and objects may be inside each other, counting both objects of a marker."""


_LEAVES = frozenset({str, int, float, bool, type(None)})


def _is_seat(value: object) -> bool:
    # Python thinks that True == 1, so a boolean would pass as a seat.
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _open(marker: object) -> tuple[list[Seat], object]:
    """Take the seats and the value out of what `$hidden` holds."""
    if not isinstance(marker, dict):
        message = "$hidden does not hold an object"
        raise ValueError(message)
    fields = cast("dict[object, object]", marker)
    if fields.keys() != {"visible_to", "value"}:
        message = "$hidden needs exactly the fields visible_to and value"
        raise ValueError(message)
    listed = fields["visible_to"]
    seats = cast("list[Seat]", listed) if isinstance(listed, list) else [-1]
    if not all(_is_seat(seat) for seat in seats) or seats != sorted(set(seats)):
        message = "visible_to is not a list of different seats in increasing order"
        raise ValueError(message)
    return seats, fields["value"]


def _unwrap(
    value: object, sees: Callable[[list[Seat]], bool], *, redacted: bool = True, depth: int = 1
) -> JsonValue:
    """Copy a value, replacing each marker by its value or by a redacted marker.

    Args:
        value: The data.
        sees: Whether a value known to these seats is shown.
        redacted: Whether the data may already hold redacted markers.
        depth: The depth of this value, if it is a list or an object.

    Returns:
        The copy.

    Raises:
        ValueError: If the data is not plain JSON with well-formed markers.
    """
    if value is None or isinstance(value, str | int | float):
        return value
    if not isinstance(value, list | dict):
        message = "the data holds something that is not JSON"
        raise ValueError(message)
    if depth > MAX_DEPTH:
        message = f"the data is nested more than {MAX_DEPTH} deep"
        raise ValueError(message)
    if isinstance(value, list):
        items = cast("list[object]", value)
        return [
            cast("JsonValue", item)
            if type(item) in _LEAVES  # Most values are, and a call for each takes longer.
            else _unwrap(item, sees, redacted=redacted, depth=depth + 1)
            for item in items
        ]

    fields = cast("dict[object, object]", value)
    if fields.keys() == {"$hidden"}:
        seats, inner = _open(fields["$hidden"])
        # Check the inside even when it is not shown, so that bad data fails for every viewer.
        shown = _unwrap(inner, sees, redacted=redacted, depth=depth + 2)
        return shown if sees(seats) else {"$redacted": True}
    if fields.keys() == {"$redacted"} and fields["$redacted"] is True:
        if not redacted:
            message = "the data is already redacted"
            raise ValueError(message)
        return {"$redacted": True}
    copy: JsonObject = {}
    for key, item in fields.items():
        if not isinstance(key, str):
            message = "an object has a key that is not text"
            raise ValueError(message)
        if key.startswith("$"):
            message = "a key that starts with $ is reserved for markers"
            raise ValueError(message)
        copy[key] = (
            cast("JsonValue", item)
            if type(item) in _LEAVES
            else _unwrap(item, sees, redacted=redacted, depth=depth + 1)
        )
    return copy


def hidden(value: object, visible_to: Iterable[Seat]) -> JsonObject:
    """Mark a value that not everyone may see.

    Args:
        value: The value, which must be plain data. It may hold more markers. It is checked with the
            rest of the state, not here.
        visible_to: The seats that know the value now, in any order. Empty means nobody.

    Returns:
        The marker, to put in the state in place of the value.

    Raises:
        ValueError: If `visible_to` holds something that is not a seat.
    """
    seats = list(visible_to)
    if not all(_is_seat(seat) for seat in seats):
        message = "visible_to holds something that is not a seat"
        raise ValueError(message)
    return {"$hidden": {"visible_to": [*sorted(set(seats))], "value": cast("JsonValue", value)}}


def mask(value: JsonValue, seat: int | None) -> JsonValue:
    """Show the data as one viewer may see it.

    Args:
        value: The data, which is not changed.
        seat: The player who is looking, or None for a spectator, who sees no hidden value.

    Returns:
        A copy in which each marker is replaced by its value, or by `{"$redacted": true}` if this
        viewer may not see it.

    Raises:
        ValueError: If the data is malformed, or `seat` is not a seat.
    """
    if seat is not None and not _is_seat(seat):
        message = "the viewer is not a seat"
        raise ValueError(message)
    return _unwrap(value, lambda seats: seat in seats)


def reveal(value: JsonValue) -> JsonValue:
    """Show the data as everyone may see it once the game is revealed.

    Args:
        value: The data, which is not changed.

    Returns:
        A copy in which each marker is replaced by its value. What was already redacted stays so.

    Raises:
        ValueError: If the data is malformed.
    """
    return _unwrap(value, lambda _: True)


def check(value: JsonValue, players: int) -> None:
    """Check data that a game sent.

    Args:
        value: The data.
        players: The number of players.

    Raises:
        ValueError: If the data is malformed, names a seat that is not in the match, is already
            redacted, or holds a number or text that other languages cannot read.
    """
    check_markers(value, players)
    _ = check_json(value)


def check_markers(value: JsonValue, players: int) -> None:
    """Check only the markers and the depth, of data that has already passed `check_json`.

    Args:
        value: The data.
        players: The number of players.

    Raises:
        ValueError: If the data is malformed, names a seat that is not in the match, or is already
            redacted.
    """

    def in_match(seats: list[Seat]) -> bool:
        if seats and seats[-1] >= players:
            message = f"visible_to names a seat that is not in a match of {players} players"
            raise ValueError(message)
        return True

    _ = _unwrap(value, in_match, redacted=False)
