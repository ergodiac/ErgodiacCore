"""Random choices for the checker: legal actions, and any JSON at all."""

import json
import math
import random
from collections.abc import Callable, Mapping, Sequence
from copy import deepcopy
from fractions import Fraction
from typing import cast, final

from pydantic import JsonValue

from ergodiac.core.legal import Items, LegalAction, ListOf, Number, Option, Rule
from ergodiac.core.models import JsonObject

__all__ = ["Chooser", "listed_action", "mutate"]

_LONG = 64
_WHOLE = 2**53 - 1


@final
class Chooser:
    """Makes every choice of one test match.

    Hypothesis makes the first ones, so that it can shorten a failure. It cannot handle very many,
    so ordinary random numbers make the rest.
    """

    def __init__(self, draw: Callable[[int], int], *, budget: int) -> None:
        """Prepare to choose.

        Args:
            draw: Asks Hypothesis for a number from 0 to one less than its argument.
            budget: How many choices to take from it.
        """
        self._draw = draw
        self._left = budget
        self._rest = random.Random(draw(1 << 32))  # noqa: S311  # reason: only test matches use it, never a real one

    def below(self, n: int) -> int:
        """Choose a number from 0 to `n - 1`. Hypothesis shortens towards 0."""
        if n <= 1:
            return 0
        if self._left:
            self._left -= 1
            return self._draw(n)
        return self._rest.randrange(n)

    def place(self, n: int) -> int:
        """Choose as `below` does, but take the first and the last more often."""
        kind = self.below(4)
        if kind <= 1:
            return kind * (n - 1)
        return self.below(n)

    def one[T](self, items: Sequence[T]) -> T:
        """Choose one of the items."""
        return items[self.below(len(items))]


def _number(rule: Number, chooser: Chooser) -> int | float:
    if rule.integer:
        low = int(rule.min)
        return low + rule.step * chooser.place((int(rule.max) - low) // rule.step + 1)
    kind = chooser.below(4)
    if kind <= 1:
        return (rule.min, rule.max)[kind]
    # A bot may send 1 as well as 1.0, so choose a whole number in the range now and then.
    low, high = max(rule.min, -_WHOLE), min(rule.max, _WHOLE)
    if kind == 2 and low <= high and math.ceil(low) <= math.floor(high):  # noqa: PLR2004  # reason: one of the four kinds chosen above
        return math.ceil(low) + chooser.below(math.floor(high) - math.ceil(low) + 1)
    if rule.places is not None:
        # In whole units of the last decimal, so that the value is the nearest double.
        unit = cast("int", 10**rule.places)
        first, last = (round(Fraction(end) * unit) for end in (rule.min, rule.max))
        return (first + chooser.below(last - first + 1)) / unit
    share = chooser.below(1 << 20) / (1 << 20)
    value = rule.min * (1 - share) + rule.max * share
    return min(max(value, rule.min), rule.max)


def _items(rule: Items, chooser: Chooser) -> list[JsonValue]:
    if rule.repeats:
        # A rule may allow a list of any length. A long one is enough.
        most = min(rule.max_items, max(rule.min_items, _LONG)) if rule.items else 0
    else:
        most = min(rule.max_items, len(rule.items))
    count = rule.min_items + chooser.place(most - rule.min_items + 1)
    left = list(rule.items)
    if rule.repeats:
        return [chooser.one(left) for _ in range(count)]
    return [left.pop(chooser.below(len(left))) for _ in range(count)]


def _objects(rule: ListOf, chooser: Chooser) -> list[JsonValue]:
    # A rule may allow a list of any length. A long one is enough.
    most = min(rule.max_items, max(rule.min_items, _LONG))
    count = rule.min_items + chooser.place(most - rule.min_items + 1)
    return [
        {name: _field(field, chooser) for name, field in rule.each.items()} for _ in range(count)
    ]


def _field(rule: Rule, chooser: Chooser) -> JsonValue:
    if isinstance(rule, Number):
        return _number(rule, chooser)
    if isinstance(rule, Option):
        return rule.options[chooser.place(len(rule.options))]
    if isinstance(rule, ListOf):
        return _objects(rule, chooser)
    return _items(rule, chooser)


def listed_action(rule: LegalAction, chooser: Chooser) -> JsonObject:
    """Choose an action that a rule allows.

    Args:
        rule: A rule that lists its fields.
        chooser: Makes the choices.

    Returns:
        The action.
    """
    return {"kind": rule.kind} | {name: _field(f, chooser) for name, f in rule.fields.items()}


def _nested(depth: int) -> JsonValue:
    value: JsonValue = []
    for _ in range(depth):
        value = [value]
    return value


_ODD: tuple[JsonValue, ...] = (
    *(None, True, False, 0, 1, -1, 2, 3, 1000, 1.0, 0.5, -0.0, 1e308, _WHOLE, -_WHOLE),
    *("", "0", "a", "\u0000", "\u00e9\U0001f3b2", "x" * 1000),
    *([], [[]], [None], [0, 0], [1, 2, 3], ["a"], [{}], {}, {"a": 1}, {"kind": "a"}, {"": None}),
    _nested(40),
)


def _places(value: JsonValue, path: tuple[str | int, ...] = ()) -> list[tuple[str | int, ...]]:
    found = [path]
    if isinstance(value, list):
        for i, item in enumerate(value[:_LONG]):
            found += _places(item, (*path, i))
    elif isinstance(value, dict):
        for key, item in value.items():
            found += _places(item, (*path, key))
    return found


def _scalars(value: JsonValue) -> list[JsonValue]:
    if isinstance(value, list):
        return [found for item in value for found in _scalars(item)]
    if isinstance(value, dict):
        return [found for key, item in value.items() for found in (key, *_scalars(item))]
    return [value]


def _odd(chooser: Chooser, known: Sequence[JsonValue] = ()) -> JsonValue:
    """Choose an odd value, or a known one if there are any.

    It is a copy, because a later change to the action would otherwise change the list for every
    check that follows.
    """
    return deepcopy(chooser.one(known or _ODD))


def _change(value: JsonValue, chooser: Chooser, known: Sequence[JsonValue]) -> JsonValue:
    """Change one value, sometimes a little and sometimes completely."""
    near: list[JsonValue] = []
    if isinstance(value, bool) or value is None:
        near = [not value]
    elif isinstance(value, int | float):
        near = [value + 1, value - 1, -value, str(value), [value]]
        if isinstance(value, int):
            near.append(float(value))
    elif isinstance(value, str):
        near = [value + "x", value[:-1], [value]]
    elif isinstance(value, list):
        near = [[*value, *value[-1:]], value[1:], value[::-1], [*value, _odd(chooser, known)]]
    else:
        near = [{**value, "extra": _odd(chooser)}, dict(list(value.items())[1:]), [value]]
    kind = chooser.below(3)
    if kind == 0:
        changed = chooser.one(near)
        big = isinstance(changed, int | float) and not abs(changed) <= _WHOLE
        return 0 if big else changed
    if kind == 1 and known:
        return chooser.one(known)
    return _odd(chooser)


def mutate(action: JsonObject, seen: Mapping[str, JsonValue], chooser: Chooser) -> JsonObject:
    """Change an action for a rule that allows any fields.

    Args:
        action: An action to start from. It is not changed.
        seen: The player's observation. Its values are often the ones that an action needs.
        chooser: Makes the choices.

    Returns:
        A different JSON object with the same kind.
    """
    new = deepcopy(action)
    known = [value for value in _scalars(dict(seen)) if value != ""][:_LONG]
    for _ in range(1 + chooser.below(3)):
        path = chooser.one([place for place in _places(new) if place != ("kind",)])
        if not path:
            # The names that an author's code asks for cannot be guessed, but these may be close.
            names = [key for key in new if key != "kind"] or [action["kind"], "x"]
            name = chooser.one(names)
            if chooser.below(2) and name in new:
                del new[str(name)]
            else:
                new[f"{name}{'_' * chooser.below(2)}"] = deepcopy(chooser.one([*known, *_ODD]))
            continue
        holder: JsonValue = new
        for part in path[:-1]:
            if isinstance(holder, dict):
                holder = holder[str(part)]
            elif isinstance(holder, list):
                holder = holder[int(part)]
        last = path[-1]
        if isinstance(holder, dict):
            holder[str(last)] = _change(holder[str(last)], chooser, known)
        elif isinstance(holder, list):
            holder[int(last)] = _change(holder[int(last)], chooser, known)
    new["kind"] = action["kind"]
    # A copy through JSON, so that no two parts of the action are the same object.
    return cast("JsonObject", json.loads(json.dumps(new)))
