"""A source of random values in which one draw is changed.

It does the same as `ergodiac.core.rng.Rng`, except for that draw. The draws after it stay the same,
because the real source makes every one of them.
"""

from collections.abc import MutableSequence, Sequence
from dataclasses import dataclass
from typing import cast, final

from ergodiac.core.replay import DrawRecord
from ergodiac.core.rng import Draw, Rng, Stream
from ergodiac.core.seeds import GameSeed

__all__ = ["Change", "changed_rng", "options"]

_PARTS = 1000


@final
@dataclass(frozen=True, slots=True)
class Change:
    """Which draw to change, and how.

    Attributes:
        draw: The number of the draw in the match, from 0.
        first: Any whole number from 0. It chooses the new value.
        second: Another one.
    """

    draw: int
    first: int
    second: int


def options(draw: DrawRecord) -> int:
    """Count the other values that a draw can be changed to, roughly.

    Args:
        draw: The draw.

    Returns:
        0 if there is no other value.
    """
    if draw.op == "random":
        return _PARTS
    if draw.op == "randint":
        return draw.args[1] - draw.args[0]
    if draw.op == "sample":
        return (draw.args[0] - 1) * draw.args[1]
    return draw.args[0] - 1


def _other(value: int, size: int, pick: int) -> int:
    """Choose a number below `size` that is not `value`."""
    return (value + 1 + pick % (size - 1)) % size


@final
class _Source:
    def __init__(self, seed: GameSeed, change: Change) -> None:
        self._real = Rng(seed)
        self._change = change
        self._record: list[Draw] = []
        self._count = 0

    def stream(self, name: str) -> "_Stream":
        return _Stream(self, self._real.stream(name), name)

    def take_record(self) -> tuple[Draw, ...]:
        _ = self._real.take_record()
        draws = tuple(self._record)
        self._record.clear()
        return draws

    def is_changed(self) -> Change | None:
        """Count a draw, and return the change if it is for this one."""
        self._count += 1
        return self._change if self._count - 1 == self._change.draw else None

    def note(self, draw: Draw) -> None:
        self._record.append(draw)


@final
class _Stream:
    def __init__(self, source: _Source, real: Stream, name: str) -> None:
        self._source = source
        self._real = real
        self._name = name

    def random(self) -> float:
        value = self._real.random()
        if change := self._source.is_changed():
            value = (value + (1 + change.first % (_PARTS - 1)) / _PARTS) % 1.0
        self._source.note(Draw(self._name, "random", (), value))
        return value

    def randint(self, a: int, b: int) -> int:
        value = self._real.randint(a, b)
        if (change := self._source.is_changed()) and a < b:
            value = a + _other(value - a, b - a + 1, change.first)
        self._source.note(Draw(self._name, "randint", (a, b), value))
        return value

    def choice[T](self, items: Sequence[T]) -> T:
        position = self._real.choice(range(len(items)))
        if (change := self._source.is_changed()) and len(items) > 1:
            position = _other(position, len(items), change.first)
        self._source.note(Draw(self._name, "choice", (len(items),), position))
        return items[position]

    def shuffle[T](self, items: MutableSequence[T]) -> None:
        items[:] = list(items)
        order = self._order(len(items), len(items), "shuffle")
        items[:] = [items[position] for position in order]

    def sample[T](self, items: Sequence[T], k: int) -> list[T]:
        return [items[position] for position in self._order(len(items), k, "sample")]

    def _order(self, size: int, k: int, op: str) -> list[int]:
        """Take `k` positions, and swap one of them with another if this draw is changed."""
        if op == "shuffle":
            order = list(range(size))
            self._real.shuffle(order)
        else:
            order = self._real.sample(range(size), k)
        if (change := self._source.is_changed()) and k and size > 1:
            order += sorted(set(range(size)) - set(order))
            i = change.first % k
            j = _other(i, size, change.second)
            order[i], order[j] = order[j], order[i]
        args = (size,) if op == "shuffle" else (size, k)
        self._source.note(Draw(self._name, op, args, tuple(order[:k])))
        return order[:k]


def changed_rng(seed: GameSeed, change: Change) -> Rng:
    """Make a source of random values with one draw changed.

    Args:
        seed: The game's seed.
        change: The change.

    Returns:
        The source. It has the methods of `Rng`, which is all that a game may use.
    """
    # `Rng` is final, so that nobody replaces it in a real match. Here that is the point.
    return cast("Rng", cast("object", _Source(seed, change)))
