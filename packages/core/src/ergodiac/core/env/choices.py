"""Short ways to say which actions are legal.

Each function builds a type from `ergodiac.core.legal`. They take ordinary lists, and have names
that read well in a game's code.
"""

from collections.abc import Iterable, Mapping, Sequence
from typing import cast

from pydantic import JsonValue

from ergodiac.core.boundary import plain
from ergodiac.core.legal import Items, LegalAction, ListOf, Number, Option, Rule

__all__ = [
    "allow",
    "allow_any",
    "decimal",
    "integer",
    "list_of",
    "number",
    "one_of",
    "simplest",
    "some_of",
]


def _check_rules(fields: Mapping[str, object]) -> None:
    for name, rule in fields.items():
        if not isinstance(rule, Number | Option | Items | ListOf):
            message = f"{name} needs a rule, such as integer(0, 5) or one_of([1, 2]), not a value"
            raise TypeError(message)


def allow(kind: str, **fields: Rule) -> LegalAction:
    """Allow one kind of action.

    Example:
        `allow("bid", amount=integer(0, 5))` allows `{"kind": "bid", "amount": 3}`.

    Args:
        kind: The name of the action.
        **fields: What each field may hold. The action must have exactly these.

    Returns:
        The rule.

    Raises:
        TypeError: If a field has a value and not a rule.
    """
    _check_rules(fields)
    return LegalAction(kind=kind, fields=fields)


def allow_any(kind: str) -> LegalAction:
    """Allow one kind of action with any fields.

    Use it only when the other rules cannot say what is allowed. The game must then define
    `Environment.refuse`, which is asked about each such action before it is applied.

    Args:
        kind: The name of the action.

    Returns:
        The rule.
    """
    return LegalAction(kind=kind, free=True)


def integer(low: int, high: int, *, step: int = 1) -> Number:
    """Let a field hold a whole number.

    Args:
        low: The smallest value.
        high: The largest value.
        step: The value must be `low` plus a multiple of this.

    Returns:
        The rule for the field.
    """
    return Number(min=low, max=high, step=step)


def number(low: float, high: float) -> Number:
    """Let a field hold any number, with or without a decimal part.

    For a price, `decimal` is a better choice.

    Args:
        low: The smallest value.
        high: The largest value.

    Returns:
        The rule for the field.
    """
    return Number(min=low, max=high, integer=False)


def decimal(low: float, high: float, *, places: int = 2) -> Number:
    """Let a field hold a number with a few decimals, such as a price.

    The game gets a float, or an int if the bot sent one. To add values exactly, turn each into
    whole units first, as in `round(price * 100)`.

    Args:
        low: The smallest value.
        high: The largest value.
        places: The most digits after the decimal point, from 1 to 15.

    Returns:
        The rule for the field.
    """
    return Number(min=low, max=high, integer=False, places=places)


def list_of(
    fields: Mapping[str, Number | Option] | None = None,
    /,
    *,
    at_most: int,
    at_least: int = 0,
    **each: Number | Option,
) -> ListOf:
    """Let a field hold a list of objects, such as orders.

    Example:
        `list_of(at_most=5, side=one_of(["buy", "sell"]), limit=decimal(0, 100))` allows
        `[{"side": "buy", "limit": 41.25}]`.

    Args:
        fields: The same as `each`, in a dictionary. It can also name a field `at_most` or
            `at_least`.
        at_most: The longest list allowed, which is at most 1000.
        at_least: The shortest list allowed.
        **each: What each field of an object may hold. An object must have exactly these.

    Returns:
        The rule for the field.

    Raises:
        TypeError: If a field has a value and not a rule, or a rule for another list. Also if the
            fields are given in both ways.
    """
    if fields is not None and each:
        message = "give the fields of list_of in a dictionary or by name, not both"
        raise TypeError(message)
    rules = each if fields is None else dict(fields)
    _check_rules(rules)
    for name, rule in cast("dict[str, object]", rules).items():
        if isinstance(rule, Items | ListOf):
            message = f"{name} is a list inside a list, which is not possible"
            raise TypeError(message)
    return ListOf(min_items=at_least, max_items=at_most, each=rules)


def _choices(values: Iterable[object]) -> tuple[JsonValue, ...]:
    if isinstance(values, set | frozenset):
        message = "a set has no fixed order, so matches could differ. Use sorted(...)"
        raise TypeError(message)
    return tuple(plain(value, f"value {i} in legal") for i, value in enumerate(values))


def one_of(values: Iterable[object]) -> Option:
    """Let a field hold one of the listed values.

    Args:
        values: From 1 to 1000 values, which must be plain data.

    Returns:
        The rule for the field.

    Raises:
        TypeError: If the values are in a set.
    """
    return Option(options=_choices(values))


def some_of(
    values: Iterable[object], *, at_most: int, at_least: int = 0, repeats: bool = False
) -> Items:
    """Let a field hold a list of the listed values, in any order.

    Args:
        values: Up to 1000 different values, which must be plain data.
        at_most: The longest list allowed, which is at most 1000.
        at_least: The shortest list allowed.
        repeats: Whether a value may appear more than once.

    Returns:
        The rule for the field.

    Raises:
        TypeError: If the values are in a set.
    """
    return Items(items=_choices(values), min_items=at_least, max_items=at_most, repeats=repeats)


def _lowest(rule: Rule) -> JsonValue:
    if isinstance(rule, Number):
        return rule.min
    if isinstance(rule, Option):
        return rule.options[0]
    if isinstance(rule, ListOf):
        return [
            {name: _lowest(field) for name, field in rule.each.items()}
            for _ in range(rule.min_items)
        ]
    if rule.repeats:
        return [rule.items[0]] * rule.min_items
    return list(rule.items[: rule.min_items])


def simplest(legal: Sequence[LegalAction]) -> dict[str, JsonValue] | None:
    """Build the first legal action, with the lowest number or first value in each field.

    Args:
        legal: The legal actions.

    Returns:
        The action, or None if every legal action takes any fields.
    """
    for rule in legal:
        if not rule.free:
            return {"kind": rule.kind} | {name: _lowest(f) for name, f in rule.fields.items()}
    return None
