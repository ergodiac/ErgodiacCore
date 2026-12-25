"""The class that a game is made from.

The guide for authors is `docs/writing-a-game.md`. The exact rules are in `specs/games/README.md`.
"""

import inspect
import types
from abc import ABC, abstractmethod
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Annotated, Any, ClassVar, Self, cast, final, get_args, get_origin

from pydantic import Field, model_validator

from ergodiac.core.env.choices import simplest
from ergodiac.core.legal import LegalAction
from ergodiac.core.models import InputModel, OutputModel
from ergodiac.core.outcome import Outcome
from ergodiac.core.rng import Rng

__all__ = ["Action", "Emitted", "Environment", "GameClass", "NoConfig", "Properties", "Turn"]

type Action = dict[str, Any]  # pyright: ignore[reportExplicitAny]  # reason: legal() already says what each field holds, so authors need no casts
type GameClass = type["Environment[Any]"]  # pyright: ignore[reportExplicitAny]  # reason: each game has its own settings type


class Properties(InputModel):
    """What is always true of a game, whatever its settings.

    Attributes:
        name: A short name in lower case, such as `kuhn_poker`.
        rules_version: Raise it by one whenever a change could alter a match. A replay can be played
            again only under the version that made it.
        min_players: The fewest players.
        max_players: The most players.
        higher_score_wins: Whether a higher score is better.
        handles_faults: Whether the game has its own rule for a bot that is late, crashes or sends
            an illegal action. If so, `Turn.faults` names the bot and `apply` decides what happens.
            If not, the competition's settings decide.
        max_steps: Play stops after this many steps, and `outcome` scores the position as it stands.
        max_step_ms: The time that the game itself may take for one step, in milliseconds. A game
            that is slower voids the match.
        max_bytes: The most data that the game may send for one step. A game that sends more voids
            the match.
    """

    name: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
    rules_version: Annotated[int, Field(ge=1)]
    min_players: Annotated[int, Field(ge=1)]
    max_players: Annotated[int, Field(le=1000)]
    higher_score_wins: bool = True
    handles_faults: bool = False
    max_steps: Annotated[int, Field(ge=1, le=1_000_000)] = 10_000
    max_step_ms: Annotated[int, Field(ge=1)] = 1000
    max_bytes: Annotated[int, Field(ge=1, le=1 << 20)] = 1 << 18

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.min_players > self.max_players:
            message = "min_players is more than max_players"
            raise ValueError(message)
        return self


class NoConfig(InputModel):
    """The settings of a game that has none."""


@final
@dataclass(frozen=True, slots=True)
class Turn:
    """What became of every request in this step. Each player who was asked is in exactly one field.

    Attributes:
        actions: The action of each player who has one. It is always legal. It may be the default
            action, if the bot failed and the competition's settings say so.
        faults: The players whose bot failed, and how: `timeout`, `invalid`, `crash`, `protocol` or
            `limit_exceeded`. Always empty unless the game sets `handles_faults`.
        forfeits: The players who are out of the match from now on. They must not be asked again.
    """

    actions: dict[int, Action]
    faults: dict[int, str]
    forfeits: frozenset[int]


@final
@dataclass(frozen=True, slots=True)
class Emitted:
    """An event that a game announced with `Environment.emit`."""

    kind: str
    payload: Mapping[str, object]
    visible_to: tuple[int, ...] | None


class Environment[C: InputModel](ABC):
    """One match of a game. Make a subclass, and answer the eight questions below.

    The type in the brackets is the game's settings: `class Bid(Environment[BidConfig])`.

    The library makes a new object for each match and calls these in a fixed order. `setup` and
    `apply` change the match. The others only answer a question, so they must not change anything or
    draw random values.

    Attributes:
        properties: What is always true of the game. Every game sets it.
        Config: The type of the settings, taken from the brackets.
        Observation: The type of what a player sees. If it is set, each observation is checked
            against it, and its format is published for the bots' authors.
        config: This match's settings.
        players: The number of players. Seats count from 0.
        rng: The only source of random values. Use `self.rng.stream("deck")`.
    """

    properties: ClassVar[Properties]
    Config: ClassVar[type[InputModel]] = NoConfig
    Observation: ClassVar[type[OutputModel] | None] = None

    @final
    def __init__(self, config: C, players: int, rng: Rng) -> None:
        self.config: C = config
        self.players: int = players
        self.rng: Rng = rng
        self._emitted: list[Emitted] = []
        self._notes: list[str] = []

    def __init_subclass__(cls) -> None:
        """Find the settings type, and refuse a class that could not work.

        Raises:
            TypeError: If the class replaces something that the library controls, or has an `async`
                method.
        """
        super().__init_subclass__()
        for name in ("__init__", "emit", "debug"):
            if name in cls.__dict__:
                message = f"{cls.__name__} cannot replace {name}. Use setup to prepare a match"
                raise TypeError(message)
        members = cast("Mapping[str, object]", cls.__dict__)
        for name, value in members.items():
            if inspect.iscoroutinefunction(value) or inspect.isasyncgenfunction(value):
                message = f"{cls.__name__}.{name} is async, but a game's methods are ordinary ones"
                raise TypeError(message)
        if "Config" not in cls.__dict__:
            bases: tuple[object, ...] = types.get_original_bases(cls)
            for base in bases:
                origin = cast("object", get_origin(base))
                if isinstance(origin, type) and issubclass(origin, Environment):
                    first = cast("object", get_args(base)[0])
                    if isinstance(first, type) and issubclass(first, InputModel):
                        cls.Config = first

    # The eight questions.

    @abstractmethod
    def setup(self) -> None:
        """Prepare the match: deal the cards, and set every attribute that the game uses."""

    @abstractmethod
    def to_act(self) -> Mapping[int, str]:
        """Who must act now?

        Returns:
            The phase for each player who must act, by seat, such as `{0: "bid", 1: "bid"}`. Several
            players act at the same time, and none sees another's action first. The phase is a short
            name for what is being asked. There is always somebody until the game is over.
        """

    @abstractmethod
    def observe(self, seat: int) -> Mapping[str, object]:
        """What does this player see?

        Args:
            seat: A player who must act now.

        Returns:
            Plain data: everything that the player may know and needs, and nothing else.
        """

    @abstractmethod
    def legal(self, seat: int) -> Sequence[LegalAction]:
        """What may this player do?

        Args:
            seat: A player who must act now.

        Returns:
            At least one rule. See `ergodiac.core.env.choices`. It is sent to the player, so it must
            not reveal anything hidden.
        """

    @abstractmethod
    def apply(self, turn: Turn) -> None:
        """What happens now?

        Change the match by the rules of the game, for all the players in `turn` together. Announce
        what happened with `emit`.

        Args:
            turn: What each player who was asked did.
        """

    @abstractmethod
    def is_over(self) -> bool:
        """Has the game ended?"""

    @abstractmethod
    def outcome(self) -> Outcome:
        """What is each player's score?

        It must work at any time after `setup`, not only at the end, because a match can be stopped
        early. The library adds the players who forfeited to `Outcome.forfeits`.
        """

    @abstractmethod
    def state(self) -> Mapping[str, object]:
        """What is the whole state of the match?

        Viewers and replays use it, never the bots.

        Returns:
            Plain data, with `hidden(value, visible_to)` around everything that some player may not
            know now.
        """

    # Two more, for games that need them.

    def default_action(self, seat: int) -> Mapping[str, object] | None:
        """What is a safe action for a player whose bot failed?

        The competition's settings decide whether it is used.

        Args:
            seat: A player who must act now.

        Returns:
            A legal action, or None if there is none, and the player then forfeits. Unless a game
            replaces this, it is the first legal action with the lowest value in each field.
        """
        return simplest(self.legal(seat))

    def refuse(self, seat: int, action: Action) -> str | None:
        """Is there something wrong with this action, which `allow_any` allowed?

        Args:
            seat: The player.
            action: The action. Its kind is right, but nothing else has been checked.

        Returns:
            Why the action is illegal, or None if it is legal. The bot is told, so it must not
            reveal anything hidden.
        """
        del seat, action  # Only a game that replaces this needs them.
        return None

    # What the library gives a game.

    @final
    def emit(
        self,
        kind: str,
        payload: Mapping[str, object] | None = None,
        *,
        visible_to: Iterable[int] | None = None,
    ) -> None:
        """Announce that something happened.

        Args:
            kind: A short name in lower case, such as `card_drawn`.
            payload: The details, as plain data. `hidden` may mark a part of it.
            visible_to: The players who are told, or None for everybody.
        """
        seats = None if visible_to is None else tuple(sorted(set(visible_to)))
        self._emitted.append(Emitted(kind, payload or {}, seats))

    @final
    def debug(self, text: str) -> None:
        """Leave a message for the organiser. Players never see it.

        Args:
            text: The message.
        """
        self._notes.append(text)

    @final
    def take_messages(self) -> tuple[list[Emitted], list[str]]:
        """Return the events and messages since the last call, and clear them. For the library."""
        taken = (self._emitted, self._notes)
        self._emitted, self._notes = [], []
        return taken
