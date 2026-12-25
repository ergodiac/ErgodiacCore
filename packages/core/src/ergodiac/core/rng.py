"""Random numbers for games: the reference implementation, in plain Python.

The rule is in `specs/random/README.md`. A faster version must give the same values, bit for bit.
"""

import struct
from collections.abc import Iterator, MutableSequence, Sequence
from dataclasses import dataclass
from typing import final

from ergodiac.core.seeds import ALGORITHM, ALGORITHM_VERSION, GameSeed

__all__ = ["Draw", "Rng", "Stream"]

_ROUNDS = 12
_MASK = 0xFFFF_FFFF
_CONSTANTS = struct.unpack("<4I", b"expand 32-byte k")
_DRAWS = 1 << 64
_LIMIT = 1 << 53
_QUARTERS = (
    # The columns, then the diagonals.
    (0, 4, 8, 12),
    (1, 5, 9, 13),
    (2, 6, 10, 14),
    (3, 7, 11, 15),
    (0, 5, 10, 15),
    (1, 6, 11, 12),
    (2, 7, 8, 13),
    (3, 4, 9, 14),
)


@final
@dataclass(frozen=True, slots=True)
class Draw:
    """One entry in the record of a match's random draws.

    Attributes:
        stream: The stream's name.
        op: The operation, such as `shuffle`.
        args: The numbers that describe the call, such as the length of the list.
        value: The result. Items are given by position, so it is always plain numbers.
    """

    stream: str
    op: str
    args: tuple[int, ...]
    value: int | float | tuple[int, ...]


def chacha_block(key: bytes, tail: tuple[int, int, int, int], rounds: int) -> tuple[int, ...]:
    """Compute one ChaCha block.

    Args:
        key: 32 bytes.
        tail: Words 12 to 15 of the state: the block number and the nonce.
        rounds: The number of rounds, which is even.

    Returns:
        The sixteen 32-bit words of the block.
    """
    start = (*_CONSTANTS, *struct.unpack("<8I", key), *tail)
    x = list(start)
    for _ in range(rounds // 2):
        for a, b, c, d in _QUARTERS:
            xa, xb, xc, xd = x[a], x[b], x[c], x[d]
            xa = (xa + xb) & _MASK
            xd ^= xa
            xd = (xd << 16 | xd >> 16) & _MASK
            xc = (xc + xd) & _MASK
            xb ^= xc
            xb = (xb << 12 | xb >> 20) & _MASK
            xa = (xa + xb) & _MASK
            xd ^= xa
            xd = (xd << 8 | xd >> 24) & _MASK
            xc = (xc + xd) & _MASK
            xb ^= xc
            xb = (xb << 7 | xb >> 25) & _MASK
            x[a], x[b], x[c], x[d] = xa, xb, xc, xd
    return tuple((word + first) & _MASK for word, first in zip(x, start, strict=True))


def _keystream(key: bytes) -> Iterator[int]:
    block = 0
    while True:
        words = chacha_block(key, (block & _MASK, block >> 32, 0, 0), _ROUNDS)
        for low, high in zip(words[::2], words[1::2], strict=True):
            yield high << 32 | low
        block += 1


@final
class Stream:
    """A named source of random values. Get one from `Rng.stream`."""

    def __init__(self, name: str, key: bytes, record: list[Draw]) -> None:
        self._name = name
        self._draws = _keystream(key)
        self._record = record

    def random(self) -> float:
        """Return a number from 0 up to but not including 1."""
        value = (next(self._draws) >> 11) / _LIMIT
        self._note("random", (), value)
        return value

    def randint(self, a: int, b: int) -> int:
        """Return an integer from `a` to `b`, including both, each equally likely.

        Args:
            a: The smallest result, at least -(2**53 - 1).
            b: The largest result, at most 2**53 - 1.

        Returns:
            The integer.

        Raises:
            ValueError: If `a` is more than `b`, or the range is too large.
            TypeError: If `a` or `b` is not an integer.
        """
        if type(a) is not int or type(b) is not int:
            message = "randint needs integers"
            raise TypeError(message)
        if not (-_LIMIT < a <= b < _LIMIT and b - a < _LIMIT):
            message = f"randint needs a <= b, within 2**53 - 1, not {a} and {b}"
            raise ValueError(message)
        value = a + self._below(b - a + 1)
        self._note("randint", (a, b), value)
        return value

    def choice[T](self, items: Sequence[T]) -> T:
        """Return one of the items, each equally likely.

        Args:
            items: At least one item.

        Returns:
            The item.

        Raises:
            ValueError: If there are no items.
        """
        if not items:
            message = "choice needs at least one item"
            raise ValueError(message)
        position = self._below(len(items))
        self._note("choice", (len(items),), position)
        return items[position]

    def shuffle[T](self, items: MutableSequence[T]) -> None:
        """Put the items in a random order, in place.

        Args:
            items: The list to shuffle.
        """
        # Fails now, before any draw, if the items cannot be replaced.
        items[:] = list(items)
        order = list(range(len(items)))
        for i in range(len(order) - 1, 0, -1):
            j = self._below(i + 1)
            order[i], order[j] = order[j], order[i]
        items[:] = [items[position] for position in order]
        self._note("shuffle", (len(order),), tuple(order))

    def sample[T](self, items: Sequence[T], k: int) -> list[T]:
        """Return `k` different items in a random order.

        Args:
            items: The items to choose from. They are not changed.
            k: How many to choose.

        Returns:
            The chosen items.

        Raises:
            ValueError: If `k` is negative or more than the number of items.
            TypeError: If `k` is not an integer.
        """
        if type(k) is not int:
            message = "sample needs an integer"
            raise TypeError(message)
        if not 0 <= k <= len(items):
            message = f"cannot choose {k} of {len(items)} items"
            raise ValueError(message)
        order = list(range(len(items)))
        for i in range(k):
            j = i + self._below(len(order) - i)
            order[i], order[j] = order[j], order[i]
        chosen = tuple(order[:k])
        self._note("sample", (len(items), k), chosen)
        return [items[position] for position in chosen]

    def _below(self, n: int) -> int:
        # Values at or above the limit are drawn again. Otherwise the low results are more likely.
        limit = _DRAWS - _DRAWS % n
        while (draw := next(self._draws)) >= limit:
            pass
        return draw % n

    def _note(self, op: str, args: tuple[int, ...], value: float | tuple[int, ...]) -> None:
        self._record.append(Draw(self._name, op, args, value))


@final
class Rng:
    """All the randomness of one match, on the game's side.

    A game draws only from here. Python's `random` may change between versions, and would make a
    replay impossible to re-run.
    """

    def __init__(self, seed: GameSeed) -> None:
        """Start from a game's seed.

        Args:
            seed: The seed that the match loop sent.

        Raises:
            ValueError: If the seed is for an algorithm that this version does not have.
        """
        known = (ALGORITHM, ALGORITHM_VERSION)
        if (seed.algorithm, seed.algorithm_version) != known:
            message = f"unknown random algorithm: {seed.algorithm} {seed.algorithm_version}"
            raise ValueError(message)
        self._seed = seed
        self._streams: dict[str, Stream] = {}
        self._record: list[Draw] = []

    def stream(self, name: str) -> Stream:
        """Return the stream with this name, which continues from where it was.

        Args:
            name: 1 to 64 characters from `a-z`, `0-9`, `_` and `.`, such as `deck`.

        Returns:
            The stream.

        Raises:
            ValueError: If the name is not valid.
        """
        if name not in self._streams:
            self._streams[name] = Stream(name, self._seed.stream_key(name), self._record)
        return self._streams[name]

    def take_record(self) -> tuple[Draw, ...]:
        """Return the draws made since the last call, in order, and clear them.

        Returns:
            The draws. They reveal hidden information.
        """
        draws = tuple(self._record)
        self._record.clear()
        return draws
