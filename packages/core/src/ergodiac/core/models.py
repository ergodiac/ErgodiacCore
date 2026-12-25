"""The two base classes for data that crosses a boundary, and a few shared field types.

Ergodiac is strict with what it receives and lenient in what others read from it. An unknown field
in a bot's reply is probably a spelling mistake, so it is an error. An unknown field in a replay was
probably added by a newer version, so it is ignored.
"""

from typing import Annotated, ClassVar

from pydantic import BaseModel, ConfigDict, Field

__all__ = ["Hash", "InputModel", "OutputModel", "Seat"]

type Seat = Annotated[int, Field(ge=0, description="A player's number, from 0.")]
type Hash = Annotated[
    str, Field(pattern=r"^[0-9a-f]{64}$", description="A SHA-256 hash in lower-case hexadecimal.")
]


class InputModel(BaseModel):
    """Data that Ergodiac receives from a bot, a game or an organiser.

    Unknown fields are an error, and values are not converted: `"3"` is not a number.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(
        frozen=True, extra="forbid", strict=True, allow_inf_nan=False
    )


class OutputModel(BaseModel):
    """Data that Ergodiac writes for others to read. Unknown fields are ignored."""

    model_config: ClassVar[ConfigDict] = ConfigDict(
        frozen=True, extra="ignore", strict=True, allow_inf_nan=False
    )
