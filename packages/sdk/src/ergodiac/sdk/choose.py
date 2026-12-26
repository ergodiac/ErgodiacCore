"""Chooses a legal move at random, from what the engine says is legal."""

from collections.abc import Mapping, Sequence
from random import Random
from typing import Any, Final

from ergodiac.sdk.move import fits

__all__ = ["choose"]

# How long a list may be, unless the rule needs more. If the message is then too long, the next one
# is tried.
_LENGTHS: Final = (100, 10, 1, 0)


class _UnknownRuleError(Exception):
    """A newer engine sent a kind of rule that this version does not know."""


def choose(
    legal: Sequence[Mapping[str, Any]], default: dict[str, Any] | None, rng: Random
) -> dict[str, Any]:
    """Choose a move that fits in one message. Each entry of `legal` is equally likely.

    Args:
        legal: The entries of the request. One that does not list its choices is skipped.
        default: What to return if no entry can be used.
        rng: The source of the random numbers.

    Returns:
        The move.

    Raises:
        ValueError: If no entry can be used, and there is no default.
    """
    entries = [entry for entry in legal if not entry.get("free")]
    rng.shuffle(entries)
    for entry in entries:
        for longest in _LENGTHS:
            try:
                fields = _fields(entry.get("fields", {}), longest, rng)
            except _UnknownRuleError:
                break
            move = {"kind": entry["kind"], **fields}
            if fits(move):
                return move
    if default is None:
        message = (
            "random_action() needs a list of choices. See what the game's documentation allows"
        )
        raise ValueError(message)
    return dict(default)


def _fields(rules: Mapping[str, Mapping[str, Any]], longest: int, rng: Random) -> dict[str, Any]:
    return {name: _value(rule, longest, rng) for name, rule in rules.items()}


def _value(rule: Mapping[str, Any], longest: int, rng: Random) -> Any:  # noqa: ANN401  # reason: any JSON value
    if "options" in rule:
        return rng.choice(rule["options"])
    if "each" in rule:
        count = _length(rule, min(rule["max_items"], longest), rng)
        return [_fields(rule["each"], longest, rng) for _ in range(count)]
    if "items" in rule:
        items = rule["items"]
        if rule.get("repeats"):
            count = _length(rule, min(rule["max_items"], longest) if items else 0, rng)
            return [rng.choice(items) for _ in range(count)]
        return rng.sample(items, _length(rule, min(rule["max_items"], longest, len(items)), rng))
    if "min" in rule and "max" in rule:
        return _number(rule, rng)
    raise _UnknownRuleError


def _length(rule: Mapping[str, Any], most: int, rng: Random) -> int:
    least = rule.get("min_items", 0)
    return rng.randint(least, max(least, most))


def _number(rule: Mapping[str, Any], rng: Random) -> int | float:
    low, high = rule["min"], rule["max"]
    if rule.get("integer", True):
        return rng.randrange(low, high + 1, rule.get("step", 1))
    if rule.get("places") is None:
        part = rng.random()
        value = low * (1 - part) + high * part
    else:
        # A whole number of the last decimal, such as cents. The division comes last, so that the
        # result is the number that a person would write.
        unit = 10 ** rule["places"]
        value = rng.randint(round(low * unit), round(high * unit)) / unit
    return min(max(value, low), high)
