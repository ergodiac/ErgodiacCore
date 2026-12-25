"""How a game tells a bot which actions are legal, and how a reply is checked against that.

A game sends a list of these with every request. The match loop checks the reply before the game
sees it. An illegal reply can be explained to the bot, because the explanation uses only the list
and the reply, never hidden information.
"""

import json
from collections.abc import Hashable, Mapping, Sequence
from dataclasses import dataclass
from typing import Annotated, Self, final

from pydantic import AfterValidator, Field, JsonValue, model_validator

from ergodiac.core.models import InputModel, check_json

__all__ = [
    "Items",
    "LegalAction",
    "LegalActions",
    "Number",
    "Option",
    "Violation",
    "violation",
]

_NAME = r"^[a-z][a-z0-9_]{0,63}$"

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


class Number(InputModel):
    """A field that holds a number.

    Attributes:
        min: The smallest value allowed.
        max: The largest value allowed.
        step: Integers only: the value is `min` plus a multiple of this.
        integer: Whether the value must be an integer.
    """

    min: int | float
    max: int | float
    step: Annotated[int, Field(ge=1)] = 1
    integer: bool = True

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
        return self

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


class LegalAction(InputModel):
    """One kind of action that is legal now.

    An action is a JSON object with a `kind` and exactly the fields listed here:

    - `{"kind": "draw"}` allows only that action.
    - `{"kind": "bid", "fields": {"amount": {"min": 0, "max": 5}}}` allows
      `{"kind": "bid", "amount": 3}`.
    - `{"kind": "order", "free": true}` allows any fields. The game then checks them itself, and
      documents what it accepts. Use it only when listing the choices is not practical.

    Attributes:
        kind: The name of the action.
        fields: What each field may hold.
        free: Whether any fields are allowed.
    """

    kind: Name
    # Each type needs a field that the others refuse, so the first that fits is the only one.
    fields: dict[Name, Annotated[Number | Option | Items, Field(union_mode="left_to_right")]] = (
        Field(default_factory=dict)
    )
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
        given = action.keys() - {"kind"}
        if missing := sorted(self.fields.keys() - given):
            name = missing[0]
            return Violation("missing_field", name, f"{self.kind} needs the field {name}")
        if extra := sorted(given - self.fields.keys()):
            shown = json.dumps(extra[0][:32])
            return Violation("unknown_field", None, f"{self.kind} has no field {shown}")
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
