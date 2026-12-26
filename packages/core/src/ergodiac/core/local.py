"""The game's side of the boundary: it runs an `Environment` and answers the runner's commands.

The match runner does not import this module. It gets a `Host`, and cannot tell where the game runs.
"""

import inspect
import json
import re
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager
from typing import Any, cast, final

from pydantic import BaseModel, JsonValue, ValidationError

from ergodiac.core.boundary import (
    COMMANDS,
    Command,
    ConfigError,
    Describe,
    GameError,
    Host,
    Refuse,
    Start,
    Step,
    explain,
    plain,
)
from ergodiac.core.env.game import Environment, GameClass, Properties, Turn
from ergodiac.core.legal import LegalAction
from ergodiac.core.models import InputModel, JsonObject
from ergodiac.core.outcome import Outcome
from ergodiac.core.replay import DrawRecord
from ergodiac.core.rng import Rng
from ergodiac.core.seeds import GameSeed, MasterSeed

__all__ = ["GameSide", "connect", "new_game"]

_MAX_DETAIL = 500
_PHASE = re.compile(r"[a-z][a-z0-9_]{0,63}")
# An answer cannot contain itself, because `plain` has copied it.
_ENCODER = json.JSONEncoder(separators=(",", ":"), allow_nan=False, check_circular=False)


def _require(condition: bool, message: str) -> None:  # noqa: FBT001  # reason: it reads like an assertion
    if not condition:
        raise GameError(message)


def _kind(value: object) -> str:
    return (
        "None. Is a return missing?" if value is None else f"a value of type {type(value).__name__}"
    )


@contextmanager
def _calling(name: str) -> Generator[None]:
    """Turn any failure of the author's code into a `GameError` that says which method failed."""
    try:
        yield
    except (GameError, ConfigError):
        raise
    except (Exception, SystemExit) as error:
        detail = explain(error) if isinstance(error, ValidationError) else str(error)
        message = f"{name} failed: {type(error).__name__}: {detail[:_MAX_DETAIL]}"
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
        if inspect.getattr_static(game, "__init__") is not Environment.__dict__["__init__"]:
            # A decorator such as `dataclass`, or another base class, can bring one.
            message = f"{game.__name__} has its own __init__. Use setup to prepare a match"
            raise GameError(message)
        self._can_refuse = (
            inspect.getattr_static(game, "refuse") is not Environment.__dict__["refuse"]
        )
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
        answer = self._answer(COMMANDS.validate_json(command))
        try:
            return _ENCODER.encode(answer).encode()
        except ValueError:
            message = "NaN and infinity are not plain data"
            raise GameError(message) from None

    def _answer(self, order: Command) -> JsonObject:
        if isinstance(order, Describe):
            return self._describe(order.config)
        if isinstance(order, Start):
            return self._start(order)
        if isinstance(order, Step):
            return self._step(order)
        answer = self._refuse(order) if isinstance(order, Refuse) else self._outcome()
        self._check_quiet()
        return answer

    @property
    def _running(self) -> "Environment[Any]":  # pyright: ignore[reportExplicitAny]  # reason: each game has its own settings type
        if self._match is None:
            message = "the match has not started"
            raise RuntimeError(message)
        return self._match

    def _settings(self, config: JsonObject) -> BaseModel:
        with _calling("Config"):
            try:
                return self._game.Config.model_validate_json(json.dumps(config))
            except ValidationError as error:
                message = f"wrong settings for {self._about.name}: {explain(error)}"
                raise ConfigError(message) from None

    def _describe(self, config: JsonObject) -> JsonObject:
        seen = self._game.Observation
        settings = self._settings(config)
        with _calling("the format of Config or Observation"):
            return {
                **self._about.model_dump(mode="json"),
                "config": settings.model_dump(mode="json"),
                "config_schema": self._game.Config.model_json_schema(),
                "observation_schema": None if seen is None else seen.model_json_schema(),
            }

    def _start(self, order: Start) -> JsonObject:
        with _calling("start"):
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
            busy=frozenset(r.seat for r in order.replies if r.busy),
        )
        self._out |= turn.forfeits
        with _calling("apply"):
            self._running.apply(turn)
        return self._position()

    def _refuse(self, order: Refuse) -> JsonObject:
        with _calling("refuse"):
            reason = cast("object", self._running.refuse(order.seat, dict(order.action)))
        if reason is None or (isinstance(reason, str) and reason):
            return {"reason": plain(reason, "the reason from refuse")}
        message = "refuse must return a reason as text, or None if the action is legal"
        raise GameError(message)

    def _check_quiet(self) -> None:
        match = self._running
        if match.rng.take_record() or any(match.take_messages()):
            message = "only setup and apply may draw random values, or call emit or debug"
            raise GameError(message)

    def _position(self) -> JsonObject:
        match = self._running
        events, notes = match.take_messages()
        draws: list[JsonValue] = [
            DrawRecord.of(draw).model_dump(mode="json") for draw in match.rng.take_record()
        ]
        with _calling("is_over"):
            over = cast("object", match.is_over())
        if not isinstance(over, bool):
            message = f"is_over must return True or False, not {_kind(over)}"
            raise GameError(message)
        with _calling("state"):
            state = plain(match.state(), "state", markers=True)
        _require(isinstance(state, dict), f"state must return a dict, not {_kind(state)}")
        position: JsonObject = {
            "requests": [] if over else self._requests(),
            "events": [
                {
                    "kind": event.kind,
                    "payload": cast("JsonObject", event.payload),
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
        self._check_quiet()
        return position

    def _asked(self) -> dict[int, str]:
        match = self._running
        with _calling("to_act"):
            answer = cast("object", match.to_act())
            if not isinstance(answer, Mapping):
                message = f'to_act must return a dict, such as {{0: "bid"}}, not {_kind(answer)}'
                raise GameError(message)
            asked = dict(cast("Mapping[object, object]", answer))
        _require(bool(asked), "to_act returned nobody, but is_over is False")
        for seat, phase in asked.items():
            _require(
                type(seat) is int and 0 <= seat < match.players,
                f"to_act has a seat that is not a whole number from 0 to {match.players - 1}",
            )
            _require(seat not in self._out, f"to_act asked player {seat}, who forfeited")
            _require(
                isinstance(phase, str) and _PHASE.fullmatch(phase) is not None,
                "to_act must give each player a phase of small letters, digits and _, such as bid",
            )
        return cast("dict[int, str]", asked)

    def _legal(self, seat: int) -> Sequence[LegalAction]:
        with _calling("legal"):
            rules = cast("object", self._running.legal(seat))
            if not isinstance(rules, list | tuple):
                message = f'legal must return a list, such as [allow("draw")], not {_kind(rules)}'
                raise GameError(message)
            items = cast("list[object] | tuple[object, ...]", rules)
            _require(bool(items), "legal returned no actions, so the player could do nothing")
            _require(
                all(isinstance(rule, LegalAction) for rule in items),
                'legal must return a list of rules, such as [allow("draw")]',
            )
            if any(rule.free for rule in cast("list[LegalAction]", items)):
                _require(
                    self._can_refuse,
                    "allow_any needs a refuse method, or the bot could send anything",
                )
            return cast("Sequence[LegalAction]", items)

    def _default(self, seat: int, legal: Sequence[LegalAction]) -> JsonValue:
        match = self._running
        with _calling("default_action"):
            default = plain(match.default_action(seat), "default_action")
        if default is None:
            return None
        if not isinstance(default, dict):
            message = 'default_action must return an action, such as {"kind": "draw"}, or None'
            raise GameError(message)
        # The host checks it against the rules, but only the game knows what `allow_any` allows.
        if any(rule.free and rule.kind == default.get("kind") for rule in legal):
            with _calling("refuse"):
                reason = cast("object", match.refuse(seat, dict(default)))
            _require(reason is None, f"refuse does not accept default_action: {reason}")
        return default

    def _requests(self) -> list[JsonValue]:
        match = self._running
        requests: list[JsonValue] = []
        for seat, phase in sorted(self._asked().items()):
            with _calling("observe"):
                observation = plain(match.observe(seat), "observation")
                _require(
                    isinstance(observation, dict),
                    f"observe must return a dict, not {_kind(observation)}",
                )
                if match.Observation is not None:
                    # An unknown field is a mistake here, though bots must ignore one.
                    _ = match.Observation.model_validate_json(
                        json.dumps(observation), extra="forbid"
                    )
            rules = self._legal(seat)
            requests.append(
                {
                    "seat": seat,
                    "phase": phase,
                    "observation": observation,
                    "legal": plain(rules, "legal"),
                    "default": self._default(seat, rules),
                }
            )
        return requests

    def _outcome(self) -> JsonObject:
        with _calling("outcome"):
            outcome = cast("object", self._running.outcome())
            if not isinstance(outcome, Outcome):
                message = f"outcome must return an Outcome, not {_kind(outcome)}"
                raise GameError(message)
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


def new_game[G: Environment[Any]](
    game: type[G], config: InputModel | None = None, *, players: int, seed: int = 0
) -> G:
    """Make a game and set it up, so that a test can call its methods and change its attributes.

    Nothing is checked, as there is no host. Use `connect` to play a match with every check.

    Args:
        game: The game's class.
        config: The settings, or None for the defaults.
        players: The number of players.
        seed: Any number from 0. The same one always gives the same match.

    Returns:
        The game, after `setup`.
    """
    rng = Rng(MasterSeed(f"{seed:064x}").game_seed())
    match = game(game.Config() if config is None else config, players, rng)
    match.setup()
    return match
