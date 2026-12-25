"""The game's side of the boundary: it runs an `Environment` and answers the runner's commands.

The match runner does not import this module. It gets a `Host`, and cannot tell where the game runs.
"""

import json
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager
from typing import Any, cast, final

from pydantic import BaseModel, JsonValue, ValidationError

from ergodiac.core.boundary import (
    COMMANDS,
    ConfigError,
    Describe,
    GameError,
    Host,
    Refuse,
    Start,
    Step,
    explain,
)
from ergodiac.core.env.game import Environment, GameClass, Properties, Turn
from ergodiac.core.models import JsonObject
from ergodiac.core.outcome import Outcome
from ergodiac.core.replay import DrawRecord
from ergodiac.core.rng import Rng
from ergodiac.core.seeds import GameSeed

__all__ = ["GameSide", "connect"]

_MAX_DEPTH = 64


def _plain(value: object, place: str, depth: int = 0) -> JsonValue:
    """Copy a game's data as plain JSON values.

    Raises:
        GameError: If something in it is not plain data. The message says where.
    """
    if value is None or isinstance(value, bool | str):
        return value
    # Exact types, because a NumPy number or an enum member would not survive the journey.
    if type(value) is int or type(value) is float:
        return value
    if depth > _MAX_DEPTH:
        message = f"{place} is nested more than {_MAX_DEPTH} deep"
        raise GameError(message)
    if isinstance(value, BaseModel):
        return _plain(value.model_dump(mode="json"), place, depth)
    if isinstance(value, list | tuple):
        items = cast("list[object] | tuple[object, ...]", value)
        return [_plain(item, f"{place}[{i}]", depth + 1) for i, item in enumerate(items)]
    if isinstance(value, Mapping):
        copy: dict[str, JsonValue] = {}
        for key, item in cast("Mapping[object, object]", value).items():
            if type(key) is not str:
                message = f"{place} has a key that is a {type(key).__name__}, and keys must be text"
                raise GameError(message)
            copy[key] = _plain(item, f"{place}.{key}", depth + 1)
        return copy
    message = f"{place} is a {type(value).__name__}, which is not plain data"
    raise GameError(message)


@contextmanager
def _calling(name: str) -> Generator[None]:
    """Turn any failure of the author's code into a `GameError` that says which method failed."""
    try:
        yield
    except GameError:
        raise
    except Exception as error:
        detail = explain(error) if isinstance(error, ValidationError) else str(error)
        message = f"{name} failed: {type(error).__name__}: {detail}"
        raise GameError(message) from error


@final
class GameSide:
    """Holds one match of a game, and answers commands about it."""

    def __init__(self, game: GameClass, *, make_rng: Callable[[GameSeed], Rng] = Rng) -> None:
        """Prepare to run a game.

        Args:
            game: The game's class.
            make_rng: How to make the source of random values. Only tests change it.

        Raises:
            GameError: If the class is not complete.
        """
        about: object = getattr(game, "properties", None)
        if not isinstance(about, Properties):
            message = f"{game.__name__} needs properties = Properties(...)"
            raise GameError(message)
        if missing := sorted(game.__abstractmethods__):
            message = f"{game.__name__} does not define {', '.join(missing)}"
            raise GameError(message)
        self._game = game
        self._about = about
        self._make_rng = make_rng
        self._out: set[int] = set()
        self._match: Environment[Any] | None = None  # pyright: ignore[reportExplicitAny]  # reason: each game has its own settings type

    def exchange(self, command: bytes) -> bytes:
        """Answer one command.

        Args:
            command: The command, as JSON.

        Returns:
            The answer, as JSON.

        Raises:
            ConfigError: If the settings are wrong.
            GameError: If the game fails. Its cause is the original error.
        """
        order = COMMANDS.validate_json(command)
        if isinstance(order, Describe):
            answer = self._describe(order.config)
        elif isinstance(order, Start):
            answer = self._start(order)
        elif isinstance(order, Step):
            answer = self._step(order)
        elif isinstance(order, Refuse):
            with _calling("refuse"):
                answer = {"reason": self._running.refuse(order.seat, dict(order.action))}
        else:
            answer = self._outcome()
        try:
            return json.dumps(answer, separators=(",", ":"), allow_nan=False).encode()
        except ValueError:
            message = "NaN and infinity are not plain data"
            raise GameError(message) from None

    @property
    def _running(self) -> "Environment[Any]":  # pyright: ignore[reportExplicitAny]  # reason: each game has its own settings type
        if self._match is None:
            message = "the match has not started"
            raise RuntimeError(message)
        return self._match

    def _settings(self, config: JsonObject) -> BaseModel:
        try:
            return self._game.Config.model_validate_json(json.dumps(config))
        except ValidationError as error:
            message = f"wrong settings for {self._about.name}: {explain(error)}"
            raise ConfigError(message) from None

    def _describe(self, config: JsonObject) -> JsonObject:
        seen = self._game.Observation
        return {
            **self._about.model_dump(mode="json"),
            "config": self._settings(config).model_dump(mode="json"),
            "config_schema": self._game.Config.model_json_schema(),
            "observation_schema": None if seen is None else seen.model_json_schema(),
        }

    def _start(self, order: Start) -> JsonObject:
        rng = self._make_rng(GameSeed(order.seed, order.algorithm, order.algorithm_version))
        self._match = self._game(self._settings(order.config), order.players, rng)
        with _calling("setup"):
            self._match.setup()
        return self._position()

    def _step(self, order: Step) -> JsonObject:
        turn = Turn(
            actions={r.seat: dict(r.action) for r in order.replies if r.action is not None},
            faults={r.seat: r.fault for r in order.replies if r.fault is not None},
            forfeits=frozenset(r.seat for r in order.replies if r.forfeit),
        )
        self._out |= turn.forfeits
        with _calling("apply"):
            self._running.apply(turn)
        return self._position()

    def _position(self) -> JsonObject:
        match = self._running
        events, notes = match.take_messages()
        draws: list[JsonValue] = [
            DrawRecord.of(draw).model_dump(mode="json") for draw in match.rng.take_record()
        ]
        with _calling("is_over"):
            over = match.is_over()
        with _calling("state"):
            state = _plain(match.state(), "state")
        position: JsonObject = {
            "requests": [] if over else self._requests(),
            "events": [
                {
                    "kind": event.kind,
                    "payload": _plain(event.payload, f"event {event.kind}"),
                    "visible_to": None if event.visible_to is None else list(event.visible_to),
                }
                for event in events
            ],
            "draws": draws,
            "state": state,
            "over": over,
            "outcome": self._outcome() if over else None,
            "debug": [*notes],
        }
        if match.rng.take_record() or any(match.take_messages()):
            message = "only setup and apply may draw random values, or call emit or debug"
            raise GameError(message)
        return position

    def _requests(self) -> list[JsonValue]:
        match = self._running
        with _calling("to_act"):
            asked = dict(match.to_act())
        requests: list[JsonValue] = []
        for seat, phase in sorted(asked.items()):
            with _calling("observe"):
                observation = _plain(match.observe(seat), "observation")
                if match.Observation is not None:
                    # An unknown field is a mistake here, though bots must ignore one.
                    _ = match.Observation.model_validate_json(
                        json.dumps(observation), extra="forbid"
                    )
            with _calling("legal"):
                legal = _plain(match.legal(seat), "legal")
            with _calling("default_action"):
                default = _plain(match.default_action(seat), "default action")
            requests.append(
                {
                    "seat": seat,
                    "phase": phase,
                    "observation": observation,
                    "legal": legal,
                    "default": default,
                }
            )
        return requests

    def _outcome(self) -> JsonObject:
        with _calling("outcome"):
            outcome = self._running.outcome()
            if not isinstance(outcome, Outcome):  # pyright: ignore[reportUnnecessaryIsInstance]  # reason: the author may not check types
                message = "it did not return an Outcome"
                raise TypeError(message)
            out = sorted(self._out | set(outcome.forfeits))
            return {**outcome.model_dump(mode="json"), "forfeits": [*out]}


def connect(game: GameClass, config: Mapping[str, object] | None = None) -> Host:
    """Run one match of a game in this process.

    Args:
        game: The game's class.
        config: The settings. Those that are left out get their defaults.

    Returns:
        The host, which the match runner or a script can use.

    Raises:
        ConfigError: If the settings are wrong.
        GameError: If the class is not complete.
    """
    settings = cast("JsonObject", dict(config or {}))
    return Host(GameSide(game).exchange, settings)
