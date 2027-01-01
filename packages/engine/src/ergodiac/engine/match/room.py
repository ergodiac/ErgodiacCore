"""How much a match may still write into its replay. The rules are in `specs/match/README.md`.

What is counted must not depend on time, or the same answers could stop a match at another step. So
each action counts with a fixed size, in place of everything about it except the action itself.
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Protocol, Self, final

from ergodiac.core.boundary import Request
from ergodiac.core.models import JsonObject
from ergodiac.core.replay import ActionRecord
from ergodiac.core.replay_file import MAX_LINE, MAX_STEP_VALUES, MAX_STEPS, MAX_VALUES

__all__ = ["Room", "Size"]


@final
@dataclass(frozen=True, slots=True)
class Size:
    """A size in the replay.

    Attributes:
        size: The bytes.
        values: The bytes `,`, `[` and `{`.
    """

    size: int
    values: int

    @classmethod
    def of(cls, data: object) -> Self:
        """Measure data as the replay writes it."""
        line = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
        return cls(len(line), sum(map(line.count, (b",", b"[", b"{"))))

    def __add__(self, other: "Size") -> "Size":
        return Size(self.size + other.size, self.values + other.values)

    def __sub__(self, other: "Size") -> "Size":
        return Size(self.size - other.size, self.values - other.values)

    def fits(self, room: "Size") -> bool:
        """Say whether both numbers are within the room."""
        return self.size <= room.size and self.values <= room.values


_NOTHING: Final = Size(0, 0)
_FIXED: Final = Size(1000, 300)
"""What counts for an action, besides the action itself."""
_LARGEST: Final = Size(210_000, 10_300)
"""The most that an action from a bot can need, with everything about it."""
_GAME_VALUES: Final = MAX_VALUES // 2


class _RoomLeft(Protocol):
    @property
    def bytes_left(self) -> int: ...
    @property
    def values_left(self) -> int: ...


@final
class Room:
    """Counts what a match writes."""

    def __init__(self, writer: _RoomLeft, players: int, max_bytes: int) -> None:
        """Start to count.

        Args:
            writer: The replay.
            players: The number of players.
            max_bytes: The most that the game may send for one step.
        """
        self._writer = writer
        self._max_bytes = max_bytes
        self._extra = _NOTHING  # What is counted beyond what was written.
        self._share = Size(MAX_STEPS // 2 // players, MAX_STEP_VALUES // 2 // players)
        self._actions = [_NOTHING] * players

    def add(self, actions: Sequence[ActionRecord]) -> None:
        """Count the actions of a step that has been written."""
        for record in actions:
            action = Size.of(record.action)
            self._extra += _FIXED + action - Size.of(record.model_dump(mode="json"))
            if record.status == "ok":
                self._actions[record.seat] += action

    def has_step(self, requests: Sequence[Request]) -> bool:
        """Say whether the largest possible next step still fits."""
        need = Size(self._max_bytes, _GAME_VALUES)
        for request in requests:
            default = _FIXED + Size.of(request.default)
            need += Size(max(_LARGEST.size, default.size), max(_LARGEST.values, default.values))
        left = Size(self._writer.bytes_left, self._writer.values_left)
        return need.fits(left - self._extra)

    def takes(self, seat: int, action: JsonObject, asked: int) -> bool:
        """Say whether a bot's action is small enough to be written.

        Args:
            seat: The player.
            action: The action.
            asked: How many players were asked in this step.
        """
        size = Size.of(action)
        line = Size(
            (MAX_LINE - self._max_bytes - 1000 * asked) // asked, _GAME_VALUES // asked - 10
        )
        return size.fits(line) and (self._actions[seat] + size).fits(self._share)
