"""The two base classes for data that crosses a boundary, and a few shared field types.

Ergodiac is strict with what it receives and lenient in what others read from it. An unknown field
in a bot's reply is probably a spelling mistake, so it is an error. An unknown field in a replay was
probably added by a newer version, so it is ignored.
"""

import math
from typing import Annotated, ClassVar

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, JsonValue

__all__ = ["Hash", "InputModel", "JsonObject", "OutputModel", "PlainObject", "Seat", "check_json"]

# JavaScript, and any language that reads JSON numbers as doubles, changes larger integers.
_MAX_INTEGER = 2**53 - 1


def _check_text(text: str) -> None:
    try:
        _ = text.encode()
    except UnicodeEncodeError:
        message = "text has half of a surrogate pair"
        raise ValueError(message) from None


def check_json[T: JsonValue | tuple[JsonValue, ...]](data: T, *, plain: bool = False) -> T:
    """Refuse data that other languages cannot read, or would read differently.

    Args:
        data: Any JSON value, or a tuple of them.
        plain: Also refuse keys that start with `$`.

    Returns:
        The same data.

    Raises:
        ValueError: If a number is not finite or an integer is beyond 2**53 - 1, if text is not
            valid Unicode, or if a key is reserved.
    """
    # A list of what is left to visit, so that deep data cannot exhaust the stack.
    left: list[JsonValue] = list(data) if isinstance(data, tuple) else [data]
    for value in left:  # It grows on the way.
        if isinstance(value, dict):
            for key in value:
                if not key.isascii():
                    _check_text(key)
                if plain and key.startswith("$"):
                    message = "keys that start with $ are reserved"
                    raise ValueError(message)
            left.extend(value.values())
        elif isinstance(value, list):
            left.extend(value)
        elif isinstance(value, str):
            if not value.isascii():
                _check_text(value)
        elif isinstance(value, float):
            if not math.isfinite(value):
                message = "NaN and infinity are not JSON numbers"
                raise ValueError(message)
        elif isinstance(value, int) and abs(value) > _MAX_INTEGER:
            message = "integers must be within 2**53 - 1"
            raise ValueError(message)
    return data


def _check_object(data: dict[str, JsonValue]) -> dict[str, JsonValue]:
    return check_json(data)


def _check_plain(data: dict[str, JsonValue]) -> dict[str, JsonValue]:
    return check_json(data, plain=True)


# Any JSON object that every language reads in the same way.
type JsonObject = Annotated[dict[str, JsonValue], AfterValidator(_check_object)]
# The same without `$` keys. Hidden values are masked only in a game's state and events, so a marker
# anywhere else would be published as it is.
type PlainObject = Annotated[dict[str, JsonValue], AfterValidator(_check_plain)]

type Seat = Annotated[int, Field(ge=0, description="A player's number, from 0.")]
type Hash = Annotated[
    str, Field(pattern=r"^[0-9a-f]{64}$", description="A SHA-256 hash in lower-case hexadecimal.")
]


class InputModel(BaseModel):
    """Data that Ergodiac receives from a bot, a game or an organiser.

    Unknown fields are an error, and values are not converted: `"3"` is not a number.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(
        frozen=True, extra="forbid", strict=True, allow_inf_nan=False, hide_input_in_errors=True
    )


class OutputModel(BaseModel):
    """Data that Ergodiac writes for others to read. Unknown fields are ignored."""

    model_config: ClassVar[ConfigDict] = ConfigDict(
        frozen=True, extra="ignore", strict=True, allow_inf_nan=False, hide_input_in_errors=True
    )
