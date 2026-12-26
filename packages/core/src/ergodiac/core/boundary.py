"""What crosses between the match runner and a game, and the checks on it.

Only JSON crosses, so a game can run in this process or in a separate one, without a change. The
runner uses this module and never sees the game's own objects. The rules are in
`specs/games/README.md`.
"""

import json
from collections.abc import Callable, Mapping, Sequence
from enum import Enum
from typing import Annotated, Literal, Self, cast, final

from pydantic import BaseModel, Field, JsonValue, TypeAdapter, ValidationError, model_validator

from ergodiac.core.hidden import check_markers
from ergodiac.core.legal import (
    LegalActions,
    ListOf,
    Number,
    Option,
    Rule,
    Violation,
    violation,
)
from ergodiac.core.models import InputModel, JsonObject, PlainObject, Seat, check_json
from ergodiac.core.outcome import Outcome
from ergodiac.core.replay import DrawRecord
from ergodiac.core.replay_file import MAX_VALUES
from ergodiac.core.seeds import GameSeed

__all__ = [
    "Command",
    "ConfigError",
    "Describe",
    "Description",
    "GameError",
    "GameEvent",
    "Host",
    "Position",
    "Refuse",
    "RefuseError",
    "Reply",
    "Request",
    "Start",
    "Step",
    "Stop",
    "Verdict",
    "explain",
    "plain",
]

_MAX_REASON = 200
_MAX_PLACE = 64
_MAX_DEPTH = 64
_MAX_INTEGER = 2**53 - 1
_MAX_ANSWER = 1 << 20
_MAX_PLAYERS = 1000
_NAME = r"^[a-z][a-z0-9_]{0,63}$"

type Text = Annotated[str, Field(min_length=1, max_length=200)]
type Schema = JsonObject


class ConfigError(ValueError):
    """The settings for a match are wrong. The organiser can correct them."""


class GameError(Exception):
    """The game broke a rule or failed. The match is void, and no bot is to blame.

    The text is for the organiser only. It can hold the message of an error in the game's own code,
    which may name a hidden value.
    """


class RefuseError(GameError):
    """The game failed when it was asked about one action. Unlike after others, the match can go on.

    The action must then not be used. Otherwise a bot that is losing could look for an action that
    makes the game fail, and so escape its loss.
    """


class Describe(InputModel):
    """Ask what a game is, and check some settings for it."""

    call: Literal["describe"] = "describe"
    config: PlainObject


class Description(InputModel):
    """What a game is.

    Attributes:
        name: The game's name.
        rules_version: The version of its rules.
        min_players: The fewest players.
        max_players: The most players.
        higher_score_wins: Whether a higher score is better.
        handles_faults: Whether the game decides what happens when a bot fails.
        background_thinking: Whether a bot may go on computing while it is not being asked.
        max_steps: When play stops.
        max_step_ms: The time that the game may take for one step.
        max_bytes: The most data that the game may send for one step.
        config: The settings that were asked about, with every default filled in.
        config_schema: The format of the settings, as JSON Schema.
        observation_schema: The format of an observation, if the game declares it.
    """

    name: Annotated[str, Field(pattern=_NAME)]
    rules_version: Annotated[int, Field(ge=1)]
    min_players: Annotated[int, Field(ge=1)]
    max_players: Annotated[int, Field(le=_MAX_PLAYERS)]
    higher_score_wins: bool
    handles_faults: bool
    background_thinking: bool
    max_steps: Annotated[int, Field(ge=1, le=1_000_000)]
    max_step_ms: Annotated[int, Field(ge=1)]
    max_bytes: Annotated[int, Field(ge=1, le=_MAX_ANSWER)]
    config: PlainObject
    config_schema: Schema
    observation_schema: Schema | None


class Start(InputModel):
    """Start a match.

    Attributes:
        call: The command's name.
        config: The settings.
        players: The number of players.
        seed: The game's seed. It is never the master seed.
        algorithm: The random number algorithm.
        algorithm_version: The version of that algorithm.
    """

    call: Literal["start"] = "start"
    config: PlainObject
    players: Annotated[int, Field(ge=1)]
    seed: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$", repr=False)]
    algorithm: str
    algorithm_version: int


class Reply(InputModel):
    """What became of one request. It has exactly one of the last three.

    Attributes:
        seat: The player who was asked.
        action: The action to apply, which is legal.
        fault: How the bot failed, for a game that handles faults itself.
        forfeit: Whether the player is out of the match from now on.
        busy: With a fault, whether the bot was still busy with an earlier request when asked.
    """

    seat: Seat
    action: PlainObject | None = None
    fault: Text | None = None
    forfeit: bool = False
    busy: bool = False

    @model_validator(mode="after")
    def _check(self) -> Self:
        if (self.action is not None) + (self.fault is not None) + self.forfeit != 1:
            message = "a reply is an action, a fault or a forfeit"
            raise ValueError(message)
        if self.busy and self.fault is None:
            message = "only a fault can say that the bot was busy"
            raise ValueError(message)
        return self


class Step(InputModel):
    """Play one step, with one reply for each request."""

    call: Literal["step"] = "step"
    replies: tuple[Reply, ...]


class Refuse(InputModel):
    """Ask the game whether an action that `allow_any` allowed is legal."""

    call: Literal["refuse"] = "refuse"
    seat: Seat
    action: PlainObject


class Verdict(InputModel):
    """The answer to `Refuse`: why the action is illegal, or None if it is legal."""

    reason: Annotated[str, Field(min_length=1)] | None


class Stop(InputModel):
    """Stop the match, and ask for the score of the position as it stands."""

    call: Literal["stop"] = "stop"


type Command = Annotated[Describe | Start | Step | Refuse | Stop, Field(discriminator="call")]


class Request(InputModel):
    """A player who must act now.

    Attributes:
        seat: The player.
        phase: A short name for what the player is asked, such as `bid`.
        observation: What the player sees.
        legal: What the player may do.
        default: A safe action, if there is one.
    """

    seat: Seat
    phase: Annotated[str, Field(pattern=_NAME)]
    observation: PlainObject
    legal: LegalActions
    default: PlainObject | None


class GameEvent(InputModel):
    """Something that happened.

    Attributes:
        kind: The event's name. Names that start with `ergodiac.` belong to the runner.
        payload: The details, which may hold markers for hidden values.
        visible_to: The players who are told, or None for everybody.
    """

    kind: Annotated[str, Field(pattern=_NAME)]
    payload: JsonObject
    visible_to: tuple[Seat, ...] | None


class Position(InputModel):
    """The match after a step.

    Attributes:
        requests: Who must act next, in seat order. Empty if the game is over.
        events: What happened, in order.
        draws: The random draws, in order. They reveal hidden information.
        state: The whole state, with markers around hidden values.
        over: Whether the game has ended.
        outcome: The result, if the game has ended.
        debug: Messages for the organiser.
    """

    requests: tuple[Request, ...]
    events: tuple[GameEvent, ...]
    draws: tuple[DrawRecord, ...]
    state: JsonObject
    over: bool
    outcome: Outcome | None
    debug: tuple[str, ...]


class _Ranks(BaseModel):
    ranks: Annotated[tuple[JsonValue, ...], Field(max_length=_MAX_PLAYERS)] | None = None


class _RanksInside(BaseModel):
    outcome: _Ranks | None = None


def explain(error: ValidationError) -> str:
    """Say what is wrong with data, without quoting anything except the names of fields.

    Args:
        error: What pydantic found.

    Returns:
        The place and the problem, for up to three problems.
    """
    parts: list[str] = []
    for detail in error.errors(include_url=False, include_context=False, include_input=False)[:3]:
        # A field's name can be any text, of any length.
        place = ".".join(json.dumps(str(part)[:_MAX_PLACE])[1:-1] for part in detail["loc"])
        problem = detail["msg"].removeprefix("Value error, ")
        if _NAME in problem:
            problem = "use a short name of small letters, digits and _"
        parts.append(f"{place}: {problem}" if place else problem)
    return "; ".join(parts)


class _NotPlainError(Exception):
    """Something is not plain data. Each level adds its part of the place on the way up."""

    def __init__(self, problem: str) -> None:
        super().__init__(problem)
        self.problem: str = problem
        self.place: str = ""


def _advice(value: object) -> str:
    if isinstance(value, Enum):
        return ". Use its .value"
    if isinstance(value, set | frozenset):
        return ". Use sorted(...)"
    if hasattr(value, "tolist"):
        return ". Use its .tolist()"
    if hasattr(value, "__float__"):
        return ". Use int(...) or float(...)"
    return ""


def _copy_scalar(value: object) -> JsonValue:
    if isinstance(value, str):
        if not value.isascii():
            try:
                _ = value.encode()
            except UnicodeEncodeError:
                message = "has half of a surrogate pair"
                raise _NotPlainError(message) from None
        return value
    # Exact types, because a NumPy number or an enum member would not survive the journey.
    if type(value) is int:
        if abs(value) > _MAX_INTEGER:
            message = "is a whole number beyond 2**53 - 1"
            raise _NotPlainError(message)
        return value
    if type(value) is float:
        if value - value != 0:
            message = "is NaN or infinity, which is not plain data"
            raise _NotPlainError(message)
        return value
    message = f"is a {type(value).__name__}, which is not plain data{_advice(value)}"
    raise _NotPlainError(message)


def _copy_key(key: object, *, markers: bool) -> str:
    if type(key) is not str:
        message = f"has a key of type {type(key).__name__}, and keys must be text"
        raise _NotPlainError(message)
    if not markers and key == "$hidden":
        message = "is marked with hidden(...), which only state and emit can use. Leave it out"
        raise _NotPlainError(message)
    if not markers and key.startswith("$"):
        message = "has a key that starts with $, which is reserved"
        raise _NotPlainError(message)
    return key


def _copy(value: object, depth: int, *, markers: bool) -> JsonValue:
    # The usual cases come first, because this runs on every value in every step.
    if (
        value is None
        or type(value) is bool
        or (type(value) is str and value.isascii())
        or (type(value) is int and -_MAX_INTEGER <= value <= _MAX_INTEGER)
    ):
        return value
    if type(value) is dict:
        return _copy_object(cast("dict[object, object]", value), depth, markers=markers)
    if type(value) is not list:
        if isinstance(value, BaseModel):
            value = value.model_dump(mode="json")
        if isinstance(value, Mapping):
            return _copy_object(cast("Mapping[object, object]", value), depth, markers=markers)
        if not isinstance(value, list | tuple):
            return _copy_scalar(value)
    _check_depth(depth)
    items: list[JsonValue] = []
    try:
        for item in cast("list[object] | tuple[object, ...]", value):
            items.append(_copy(item, depth + 1, markers=markers))  # noqa: PERF401  # reason: the length says where it failed
    except _NotPlainError as error:
        error.place = f"[{len(items)}]{error.place}"
        raise
    return items


def _copy_object(
    value: Mapping[object, object], depth: int, *, markers: bool
) -> dict[str, JsonValue]:
    _check_depth(depth)
    copy: dict[str, JsonValue] = {}
    for key, item in value.items():
        name = _copy_key(key, markers=markers)
        try:
            copy[name] = _copy(item, depth + 1, markers=markers)
        except _NotPlainError as error:
            error.place = f".{name}{error.place}"
            raise
    return copy


def _check_depth(depth: int) -> None:
    if depth > _MAX_DEPTH:
        message = f"is nested more than {_MAX_DEPTH} deep"
        raise _NotPlainError(message)


def plain(value: object, name: str, *, markers: bool = False) -> JsonValue:
    """Copy a game's data as plain JSON values.

    Args:
        value: The data. Tuples become lists, and a pydantic model becomes an object.
        name: What the data is, for the message.
        markers: Whether it may hold markers for hidden values. The host checks their form.

    Returns:
        The copy, which no later change to the original can alter.

    Raises:
        GameError: If something in it is not plain data. The message says where.
    """
    try:
        return _copy(value, 1, markers=markers)
    except _NotPlainError as error:
        message = f"{name}{error.place} {error.problem}"
        raise GameError(message) from None


def _printable(text: str) -> str:
    """Shorten a game's text, which goes to a bot and into logs, and make it printable ASCII."""
    shown = ""
    for char in text[:_MAX_REASON]:
        piece = json.dumps(char)[1:-1]
        if len(shown) + len(piece) > _MAX_REASON:
            break
        shown += piece
    return shown


def _check_rule(rule: Rule) -> None:
    """Check the values that a rule sends to a player.

    Raises:
        ValueError: If another language cannot read one, or it holds a marker.
    """
    if isinstance(rule, ListOf):
        for field in rule.each.values():
            _check_rule(field)
    elif isinstance(rule, Number):
        _ = check_json((rule.min, rule.max, rule.step))
    else:
        # A marker here would be sent to the player as it is.
        _ = check_json(rule.options if isinstance(rule, Option) else rule.items, plain=True)


def _require(condition: bool, message: str) -> None:  # noqa: FBT001  # reason: it reads like an assertion
    if not condition:
        raise GameError(message)


@final
class Host:
    """Runs one match of a game for the match runner, and checks everything that the game sends.

    A game may be faulty or hostile. Whatever it sends is checked here before anybody else sees it,
    and a failure is a `GameError`. After one, the match is over and cannot go on.
    """

    def __init__(self, exchange: Callable[[bytes], bytes], config: JsonObject) -> None:
        """Meet a game.

        Args:
            exchange: Sends one command to the game and returns the answer, both as JSON.
                `ergodiac.core.local.connect` makes one for a game in this process.
            config: The settings for the match. Those that are left out get their defaults.

        Raises:
            ConfigError: If the settings are wrong.
            GameError: If the game fails.
        """
        self._exchange = exchange
        self._pending: dict[int, Request] = {}
        self._accepted: dict[int, str] = {}
        self._out: set[int] = set()
        self._players = 0
        self._running = False
        try:
            command = Describe(config=config)
        except ValidationError as error:
            message = f"the settings are not plain data: {explain(error)}"
            raise ConfigError(message) from None
        self.description: Description = self._ask(command, Description, _MAX_ANSWER)
        about = self.description
        _require(about.min_players <= about.max_players, "min_players is more than max_players")

    def start(self, players: int, seed: GameSeed) -> Position:
        """Start the match.

        Args:
            players: The number of players.
            seed: The game's seed.

        Returns:
            The position after the deal.

        Raises:
            ConfigError: If the game is not for this number of players.
            GameError: If the game fails or sends something wrong.
            RuntimeError: If the match has already started.
        """
        if self._players:
            message = "a host runs one match"
            raise RuntimeError(message)
        about = self.description
        if not about.min_players <= players <= about.max_players:
            message = f"{about.name} is for {about.min_players} to {about.max_players} players"
            raise ConfigError(message)
        self._players = players
        command = Start(
            config=about.config,
            players=players,
            seed=seed.hex,
            algorithm=seed.algorithm,
            algorithm_version=seed.algorithm_version,
        )
        return self._accept(command)

    def problem(self, seat: int, action: JsonObject) -> Violation | None:
        """Check a bot's action, before it is applied.

        Args:
            seat: The player, who must have a request now.
            action: The bot's action.

        Returns:
            Why the action is illegal, or None if it is legal.

        Raises:
            RefuseError: If the game fails. The match can go on, without this action.
            ValueError: If the player has no request now.
        """
        if seat not in self._pending:
            message = f"player {seat} has no request now"
            raise ValueError(message)
        found = violation(action, self._pending[seat].legal)
        if found is not None or not self._is_free(seat, action):
            return found
        try:
            command = Refuse(seat=seat, action=cast("JsonObject", _copy(action, 1, markers=False)))
        except _NotPlainError as error:
            place = f"{action['kind']}{error.place}"
            return Violation("bad_value", None, _printable(f"{place} {error.problem}"))
        try:
            reason = self._ask(command, Verdict, self.description.max_bytes).reason
        except GameError as error:
            raise RefuseError(str(error)) from error
        if reason is None:
            self._accepted[seat] = json.dumps(action)
            return None
        return Violation("refused", None, _printable(reason))

    def step(self, replies: Sequence[Reply]) -> Position:
        """Play one step.

        Args:
            replies: One reply for each request. Check a bot's action with `problem` first.

        Returns:
            The new position.

        Raises:
            GameError: If the game fails or sends something wrong.
            RuntimeError: If no match is running.
            ValueError: If the replies do not match the requests, or have an illegal action, or a
                fault that this game does not handle.
        """
        self._check_running()
        if sorted(reply.seat for reply in replies) != sorted(self._pending):
            message = "a step needs one reply for each request"
            raise ValueError(message)
        if not self.description.handles_faults and any(reply.fault for reply in replies):
            message = f"{self.description.name} does not handle faults"
            raise ValueError(message)
        for reply in replies:
            if reply.action is not None and (wrong := self._wrong(reply.seat, reply.action)):
                message = f"player {reply.seat}'s action is illegal: {wrong.reason}"
                raise ValueError(message)
        self._out |= {reply.seat for reply in replies if reply.forfeit}
        return self._accept(Step(replies=tuple(sorted(replies, key=lambda reply: reply.seat))))

    def stop(self) -> Outcome:
        """Stop the match early, such as at the step limit, and score the position as it stands.

        Returns:
            The result.

        Raises:
            GameError: If the game fails or sends something wrong.
            RuntimeError: If no match is running.
        """
        self._check_running()
        _ = self._end()
        outcome = self._ask(Stop(), Outcome, self.description.max_bytes)
        self._check_outcome(outcome)
        return outcome

    def _is_free(self, seat: int, action: JsonObject) -> bool:
        """Say whether only the game can check this action, which one of its rules allows."""
        rules = self._pending[seat].legal
        return any(rule.free and rule.kind == action["kind"] for rule in rules)

    def _wrong(self, seat: int, action: JsonObject) -> Violation | None:
        request = self._pending[seat]
        found = violation(action, request.legal)
        if found is not None or not self._is_free(seat, action):
            return found
        # The game is not asked again about an action that it has just accepted.
        if json.dumps(action) in (self._accepted.get(seat), json.dumps(request.default)):
            return None
        return self.problem(seat, action)

    def _check_running(self) -> None:
        if not self._running:
            message = "no match is running"
            raise RuntimeError(message)

    def _end(self) -> dict[int, Request]:
        """Take the match as over, until the game has given a good answer."""
        pending, self._pending, self._running = self._pending, {}, False
        return pending

    def _ask[T: InputModel](self, command: Command, answer: type[T], limit: int) -> T:
        data = self._exchange(command.model_dump_json().encode())
        _require(len(data) <= limit, f"the game sent {len(data)} bytes, and its limit is {limit}")
        # Many small values need far more memory than their text, and a replay limits them as well.
        values = sum(map(data.count, (b",", b"[", b"{")))
        _require(values <= MAX_VALUES // 2, f"the game sent more than {MAX_VALUES // 2} values")
        try:
            if values > _MAX_PLAYERS:
                # Checking the ranks takes time that grows with the square of their number.
                _ = (_Ranks if answer is Outcome else _RanksInside).model_validate_json(data)
            # Some of the types inside ignore an unknown field when a replay is read.
            return answer.model_validate_json(data, extra="forbid")
        except ValidationError as error:
            message = f"the game sent a wrong answer to {command.call}: {explain(error)}"
            raise GameError(message) from None

    def _accept(self, command: Start | Step) -> Position:
        _ = self._end()
        self._accepted = {}
        position = self._ask(command, Position, self.description.max_bytes)
        self._check(position)
        self._pending = {request.seat: request for request in position.requests}
        self._running = not position.over
        return position

    def _check(self, position: Position) -> None:
        """Check what the types alone cannot say."""
        seats = [request.seat for request in position.requests]
        _require(seats == sorted(set(seats)), "each player is asked once, in seat order")
        _require(
            all(seat < self._players for seat in seats), "a player who does not exist was asked"
        )
        _require(self._out.isdisjoint(seats), "a player who forfeited was asked to act")
        _require(
            bool(seats) != position.over, "somebody must act until the game is over, not after"
        )
        _require((position.outcome is not None) == position.over, "a result comes only at the end")
        for request in position.requests:
            self._check_legal(request)
        for draw in position.draws:
            numbers = draw.value if isinstance(draw.value, tuple) else (draw.value,)
            try:
                _ = check_json((*draw.args, *numbers))
            except ValueError as error:
                message = f"a random draw is wrong: {error}"
                raise GameError(message) from None
        try:
            # Their type, `JsonObject`, has already checked the numbers and the text.
            check_markers(position.state, self._players)
            for event in position.events:
                check_markers(event.payload, self._players)
                if "$hidden" in event.payload:
                    message = "mark the values in an event's payload, not all of it"
                    raise GameError(message)
        except ValueError as error:
            message = f"a hidden value is marked wrongly: {error}"
            raise GameError(message) from None
        told = [seat for event in position.events for seat in event.visible_to or ()]
        _require(all(seat < self._players for seat in told), "an event is for an unknown player")
        if position.outcome is not None:
            self._check_outcome(position.outcome)

    def _check_legal(self, request: Request) -> None:
        try:
            for rule in request.legal:
                for field in rule.fields.values():
                    _check_rule(field)
        except ValueError as error:
            message = f"player {request.seat}'s legal actions are wrong: {error}"
            raise GameError(message) from None
        if request.default is not None:
            wrong = violation(request.default, request.legal)
            reason = "" if wrong is None else wrong.reason[:_MAX_REASON]
            _require(
                wrong is None, f"player {request.seat}'s default action is not legal: {reason}"
            )

    def _check_outcome(self, outcome: Outcome) -> None:
        _require(len(outcome.scores) == self._players, "the result needs one score for each player")
        _require(self._out <= set(outcome.forfeits), "the result leaves out a player who forfeited")


COMMANDS: TypeAdapter[Command] = TypeAdapter(Command)
"""Reads a command, for the game's side."""
