"""How a game tells a bot which actions are legal, and how a reply is checked against that.

A game sends a list of these with every request. The match loop checks the reply before the game
sees it. An illegal reply can be explained to the bot, because the explanation uses only the list
and the reply, never hidden information.
"""

import json
from collections.abc import Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Annotated, Self, final

from pydantic import AfterValidator, Field, JsonValue, model_validator

from ergodiac.core.models import InputModel, check_json

__all__ = [
    "Items",
    "LegalAction",
    "LegalActions",
    "ListOf",
    "Number",
    "Option",
    "Violation",
    "violation",
]

_NAME = r"^[a-z][a-z0-9_]{0,63}$"
_MAX_INTEGER = 2**53 - 1

type Name = Annotated[str, Field(pattern=_NAME)]
type Choices = Annotated[tuple[JsonValue, ...], AfterValidator(check_json), Field(max_length=1000)]


@final
@dataclass(frozen=True, slots=True)
class Violation:
    """Why an action is illegal.

    Attributes:
        code: `unknown_kind`, `missing_field`, `unknown_field` or `bad_value`. Or `refused`, if the
            game's own `refuse` method found the problem.
        field: The field at fault. None for `unknown_field`, because that name is the bot's own
            text. `reason` shows it safely.
        reason: The same in words, for the bot's author. It is printable ASCII.
    """

    code: str
    field: str | None
    reason: str


def _same(a: JsonValue, b: JsonValue) -> bool:
    """Compare JSON values. In Python True equals 1, but in JSON it does not.

    The work is limited by the smaller value, so a huge reply costs no more than a small one.
    """
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(map(_same, a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same(value, b[key]) for key, value in a.items())
    return a == b


def _find(value: JsonValue, choices: Sequence[JsonValue]) -> int | None:
    return next((i for i, choice in enumerate(choices) if _same(choice, value)), None)


def _key(value: JsonValue) -> Hashable:
    """Make a key for a dictionary. Two keys are equal exactly when `_same` says the values are."""
    if isinstance(value, list):
        return ("list", tuple(map(_key, value)))
    if isinstance(value, dict):
        return ("dict", frozenset((name, _key(item)) for name, item in value.items()))
    return (isinstance(value, bool), value)


def _is_none(value: object) -> bool:
    return value is None


def _wrong_names(given: Iterable[str], wanted: Iterable[str]) -> tuple[str | None, str] | None:
    """Compare the names of the fields with those of the rule.

    Returns:
        The field that is missing, or None if there is one too many. Then the same in words.
    """
    given, wanted = set(given), set(wanted)
    if missing := sorted(wanted - given):
        return missing[0], f"needs the field {missing[0]}"
    if extra := sorted(given - wanted):
        return None, f"has no field {json.dumps(extra[0][:32])}"
    return None


class Number(InputModel):
    """A field that holds a number.

    Attributes:
        min: The smallest value allowed.
        max: The largest value allowed.
        step: Integers only: the value is `min` plus a multiple of this.
        integer: Whether the value must be an integer.
        places: Not for integers: the most digits after the decimal point, or None for any number
            of them. The value is then the double nearest to such a decimal.
    """

    min: int | float
    max: int | float
    step: Annotated[int, Field(ge=1)] = 1
    integer: bool = True
    places: Annotated[int, Field(ge=1, le=15)] | None = Field(default=None, exclude_if=_is_none)

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.min > self.max:
            message = "min is more than max"
            raise ValueError(message)
        if self.integer and not (isinstance(self.min, int) and isinstance(self.max, int)):
            message = "min and max of an integer field are integers"
            raise ValueError(message)
        if not self.integer and self.step != 1:
            message = "step is for integer fields"
            raise ValueError(message)
        if self.places is not None:
            self._check_places(self.places)
        return self

    def _check_places(self, places: int) -> None:
        if self.integer:
            message = "places is not for integer fields"
            raise ValueError(message)
        for value in (self.min, self.max):
            if round(value, places) != value:
                message = f"min and max have at most {places} decimals"
                raise ValueError(message)
            # Each value can then be made as a whole number divided by a power of ten. The limit is
            # made in the same way, because the nearest double can lie just above the decimal.
            if abs(value) > _MAX_INTEGER / 10**places:
                message = f"min and max are too large for {places} decimals"
                raise ValueError(message)

    def problem(self, value: JsonValue) -> str | None:
        """Say what is wrong with a value.

        Args:
            value: The value in the bot's reply.

        Returns:
            The problem, or None if the value is allowed.
        """
        if isinstance(value, bool) or not isinstance(value, int | float):
            return "is not a number"
        if self.integer and not isinstance(value, int):
            return "is not an integer"
        if not self.min <= value <= self.max:
            return f"is outside {self.min} to {self.max}"
        if self.integer and (value - self.min) % self.step:
            return f"is not {self.min} plus a multiple of {self.step}"
        # `round` gives the double nearest to a decimal, so 0.07 stays as it is.
        if self.places is not None and round(value, self.places) != value:
            return f"has more than {self.places} decimals"
        return None


class Option(InputModel):
    """A field that holds one of the listed values.

    Attributes:
        options: The values allowed. They can be any JSON, such as `[2, 5]` for a card's place.
    """

    options: Annotated[Choices, Field(min_length=1)]

    def problem(self, value: JsonValue) -> str | None:
        """Say what is wrong with a value.

        Args:
            value: The value in the bot's reply.

        Returns:
            The problem, or None if the value is allowed.
        """
        return "is not one of the options" if _find(value, self.options) is None else None


class Items(InputModel):
    """A field that holds a list, with each item taken from the listed values.

    Attributes:
        items: The different values allowed in the list. Name equal cards by their places. It may be
            empty if the list may be.
        min_items: The shortest list allowed.
        max_items: The longest list allowed, which is at most 1000.
        repeats: Whether a value may appear more than once.
    """

    items: Choices
    min_items: Annotated[int, Field(ge=0)] = 0
    max_items: Annotated[int, Field(ge=0, le=1000)]
    repeats: bool = False

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.min_items > self.max_items:
            message = "min_items is more than max_items"
            raise ValueError(message)
        if len({_key(item) for item in self.items}) < len(self.items):
            message = "items must be different"
            raise ValueError(message)
        most = self.max_items if self.repeats and self.items else len(self.items)
        if self.min_items > most:
            message = "there are not enough items to fill the list"
            raise ValueError(message)
        return self

    def problem(self, value: JsonValue) -> str | None:
        """Say what is wrong with a value.

        Args:
            value: The value in the bot's reply.

        Returns:
            The problem, or None if the value is allowed.
        """
        if not isinstance(value, list):
            return "is not a list"
        if not self.min_items <= len(value) <= self.max_items:
            return f"does not have {self.min_items} to {self.max_items} items"
        # Comparing each pair would let one long reply take a large part of a second.
        allowed = {_key(item) for item in self.items}
        found = {_key(item) for item in value}
        if not found <= allowed:
            return "has an item that is not one of the options"
        if not self.repeats and len(found) < len(value):
            return "has the same item twice"
        return None


class ListOf(InputModel):
    """A field that holds a list of objects, such as orders.

    Attributes:
        min_items: The shortest list allowed.
        max_items: The longest list allowed, which is at most 1000.
        each: What each field of an object may hold. An object has exactly these fields, and none of
            them is a list with rules of its own.
    """

    min_items: Annotated[int, Field(ge=0)] = 0
    max_items: Annotated[int, Field(ge=0, le=1000)]
    each: Annotated[
        dict[Name, Annotated[Number | Option, Field(union_mode="left_to_right")]],
        Field(min_length=1),
    ]

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.min_items > self.max_items:
            message = "min_items is more than max_items"
            raise ValueError(message)
        return self

    def problem(self, value: JsonValue) -> str | None:
        """Say what is wrong with a value.

        Args:
            value: The value in the bot's reply.

        Returns:
            The problem, or None if the value is allowed. It counts the items from 1.
        """
        if not isinstance(value, list):
            return "is not a list"
        if not self.min_items <= len(value) <= self.max_items:
            return f"does not have {self.min_items} to {self.max_items} items"
        # Comparing each item with each option would let one long reply take seconds.
        options = {
            name: {_key(option) for option in rule.options}
            for name, rule in self.each.items()
            if isinstance(rule, Option)
        }
        for number, item in enumerate(value, start=1):
            if not isinstance(item, dict):
                return f"item {number} is not an object"
            if wrong := _wrong_names(item, self.each):
                return f"item {number} {wrong[1]}"
            for name, rule in self.each.items():
                if name in options and _key(item[name]) in options[name]:
                    continue
                if problem := rule.problem(item[name]):
                    return f"item {number}: {name} {problem}"
        return None


type Rule = Number | Option | Items | ListOf
"""What a field may hold."""


class LegalAction(InputModel):
    """One kind of action that is legal now.

    An action is a JSON object with a `kind` and exactly the fields listed here:

    - `{"kind": "draw"}` allows only that action.
    - `{"kind": "bid", "fields": {"amount": {"min": 0, "max": 5}}}` allows
      `{"kind": "bid", "amount": 3}`.
    - `{"kind": "order", "free": true}` allows any fields. The game then checks them itself, and
      documents what it accepts. Use it only when no other rule can say what is allowed.

    Attributes:
        kind: The name of the action.
        fields: What each field may hold.
        free: Whether any fields are allowed.
    """

    kind: Name
    # Each type needs a field that the others refuse, so the first that fits is the only one.
    fields: dict[
        Name, Annotated[Number | Option | Items | ListOf, Field(union_mode="left_to_right")]
    ] = Field(default_factory=dict)
    free: bool = False

    @model_validator(mode="after")
    def _check(self) -> Self:
        if "kind" in self.fields:
            message = "a field cannot be called kind"
            raise ValueError(message)
        if self.free and self.fields:
            message = "a free action lists no fields"
            raise ValueError(message)
        return self

    def problem(self, action: Mapping[str, JsonValue]) -> Violation | None:
        """Say what is wrong with an action of this kind.

        Args:
            action: The bot's action.

        Returns:
            The problem, or None if the action is legal.
        """
        if self.free:
            return None
        if wrong := _wrong_names(action.keys() - {"kind"}, self.fields):
            name, text = wrong
            code = "unknown_field" if name is None else "missing_field"
            return Violation(code, name, f"{self.kind} {text}")
        for name, rule in self.fields.items():
            if problem := rule.problem(action[name]):
                return Violation("bad_value", name, f"{name} {problem}")
        return None


type LegalActions = Annotated[tuple[LegalAction, ...], Field(min_length=1, max_length=1000)]


def violation(action: Mapping[str, JsonValue], legal: Sequence[LegalAction]) -> Violation | None:
    """Check an action against the legal ones.

    Args:
        action: The bot's action.
        legal: What the game said is legal.

    Returns:
        Why the action is illegal, or None if it is legal.
    """
    rules = [rule for rule in legal if rule.kind == action.get("kind")]
    if not rules:
        kinds = ", ".join(sorted({rule.kind for rule in legal}))
        return Violation("unknown_kind", "kind", f"kind is not one of: {kinds}")
    given = action.keys() - {"kind"}
    # The rule with the most similar fields is the one that the bot probably meant.
    rules.sort(key=lambda rule: len(rule.fields.keys() ^ given))
    problems = [rule.problem(action) for rule in rules]
    return None if None in problems else problems[0]
