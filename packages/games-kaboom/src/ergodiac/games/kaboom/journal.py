"""The events of a match: who is told what, and when."""

from typing import Final, final

__all__ = ["Event", "Journal"]

type Event = dict[str, object]


@final
class Journal:
    """Numbers the events, and keeps the last ones for the players' requests."""

    def __init__(self, limit: int) -> None:
        """Start an empty journal that keeps `limit` public events."""
        self.clock: int = 0
        self.step: Final[list[tuple[int | None, Event]]] = []
        self._limit: Final = limit
        self._kept: Final[list[tuple[int | None, Event]]] = []
        self._public: int = 0

    def say(self, kind: str, **fields: object) -> None:
        """Tell everybody that something happened."""
        self.clock += 1
        self._add(None, kind, fields)
        self._public += 1
        # What was told in private goes together with the public event before it.
        while self._public > self._limit or self._kept[0][0] is not None:
            self._public -= self._kept.pop(0)[0] is None

    def tell(self, seat: int, kind: str, **fields: object) -> None:
        """Tell one player something.

        It has the number of the last public event. With a number of its own, the others would see a
        gap, and know that somebody was told something.
        """
        self._add(seat, kind, fields)

    def _add(self, seat: int | None, kind: str, fields: Event) -> None:
        entry = (seat, {"at": self.clock, "kind": kind, **fields})
        self.step.append(entry)
        self._kept.append(entry)

    def seen_by(self, seat: int) -> list[Event]:
        """Return the kept events that this player was told."""
        return [event for to, event in self._kept if to is None or to == seat]
