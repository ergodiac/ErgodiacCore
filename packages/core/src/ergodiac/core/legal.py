"""How a game tells a bot which actions are legal, and how a reply is checked against that.

A game sends a list of these with every request. The match loop checks the reply before the game
sees it. An illegal reply can be explained to the bot, because the explanation uses only the list
and the reply, never hidden information.
"""

import json
from collections.abc import Mapping, Sequence
from typing import Annotated, Literal, Self

from pydantic import Field, JsonValue, model_validator

from ergodiac.core.models import InputModel

__all__ = ["Items", "LegalAction", "LegalActions", "Number", "Option", "violation"]

type Options = Annotated[tuple[JsonValue, ...], Field(min_length=1)]


def _text(value: JsonValue) -> str:
    # Python thinks that True == 1 == 1.0. As JSON text they differ.
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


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

    options: Options

    def problem(self, value: JsonValue) -> str | None:
        """Say what is wrong with a value.

        Args:
            value: The value in the bot's reply.

        Returns:
            The problem, or None if the value is allowed.
        """
        allowed = {_text(option) for option in self.options}
        return None if _text(value) in allowed else "is not one of the options"


class Items(InputModel):
    """A field that holds a list, with each item taken from the listed values.

    Attributes:
        items: The values allowed in the list.
        min_items: The shortest list allowed.
        max_items: The longest list allowed.
        repeats: Whether a value may appear more than once.
    """

    items: Options
    min_items: Annotated[int, Field(ge=0)] = 0
    max_items: Annotated[int, Field(ge=0)]
    repeats: bool = False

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
            The problem, or None if the value is allowed.
        """
        if not isinstance(value, list):
            return "is not a list"
        if not self.min_items <= len(value) <= self.max_items:
            return f"does not have {self.min_items} to {self.max_items} items"
        texts = [_text(item) for item in value]
        if not set(texts) <= {_text(item) for item in self.items}:
            return "has an item that is not one of the options"
        if not self.repeats and len(set(texts)) < len(texts):
            return "has the same item twice"
        return None


class LegalAction(InputModel):
    """One kind of action that is legal now.

    An action is a JSON object with a `kind` and exactly the fields listed here:

    - `{"kind": "draw"}` allows only that action.
    - `{"kind": "bid", "fields": {"amount": {"min": 0, "max": 5}}}` allows
      `{"kind": "bid", "amount": 3}`.
    - `{"kind": "order", "free": true}` allows any fields. The game's published action format still
      applies. Use it only when listing the choices is not practical.

    Attributes:
        kind: The name of the action.
        fields: What each field may hold.
        free: Whether any fields are allowed.
    """

    kind: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
    fields: dict[str, Number | Option | Items] = Field(default_factory=dict)
    free: Literal[True] | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        if "kind" in self.fields:
            message = "a field cannot be called kind"
            raise ValueError(message)
        if self.free and self.fields:
            message = "a free action lists no fields"
            raise ValueError(message)
        return self

    def problem(self, action: Mapping[str, JsonValue]) -> str | None:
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
            return f"{self.kind} needs the field {missing[0]}"
        if extra := sorted(given - self.fields.keys()):
            return f"{self.kind} has no field {_text(extra[0][:64])}"
        for name, rule in self.fields.items():
            if problem := rule.problem(action[name]):
                return f"{name} {problem}"
        return None


type LegalActions = Annotated[tuple[LegalAction, ...], Field(min_length=1)]


def violation(action: Mapping[str, JsonValue], legal: Sequence[LegalAction]) -> str | None:
    """Check an action against the legal ones.

    Args:
        action: The bot's action.
        legal: What the game said is legal.

    Returns:
        Why the action is illegal, in words that the bot's author can be shown, or None if it is
        legal.
    """
    kind = action.get("kind")
    problems = [rule.problem(action) for rule in legal if rule.kind == kind]
    if not problems:
        return "kind is not one of: " + ", ".join(sorted({rule.kind for rule in legal}))
    return None if None in problems else problems[0]
