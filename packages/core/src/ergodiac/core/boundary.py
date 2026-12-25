"""What crosses between the match runner and a game, and the checks on it.

Only JSON crosses, so a game can run in this process or in a separate one, without a change. The
runner uses this module and never sees the game's own objects. The rules are in
`specs/games/README.md`.
"""

import json
from collections.abc import Callable, Sequence
from typing import Annotated, Literal, Self, final

from pydantic import Field, TypeAdapter, ValidationError, model_validator

from ergodiac.core.hidden import check
from ergodiac.core.legal import LegalActions, Violation, violation
from ergodiac.core.models import InputModel, JsonObject, PlainObject, Seat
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
    "Reply",
    "Request",
    "Start",
    "Step",
    "Stop",
    "Verdict",
    "explain",
]

_MAX_REASON = 200

type Text = Annotated[str, Field(min_length=1, max_length=200)]
type Schema = JsonObject


class ConfigError(ValueError):
    """The settings for a match are wrong. The organiser can correct them."""


class GameError(Exception):
    """The game broke a rule or failed. The match is void, and no bot is to blame."""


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
        max_steps: When play stops.
        max_step_ms: The time that the game may take for one step.
        max_bytes: The most data that the game may send for one step.
        config: The settings that were asked about, with every default filled in.
        config_schema: The format of the settings, as JSON Schema.
        observation_schema: The format of an observation, if the game declares it.
    """

    name: str
    rules_version: int
    min_players: int
    max_players: int
    higher_score_wins: bool
    handles_faults: bool
    max_steps: int
    max_step_ms: int
    max_bytes: int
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
    """

    seat: Seat
    action: PlainObject | None = None
    fault: Text | None = None
    forfeit: bool = False

    @model_validator(mode="after")
    def _check(self) -> Self:
        if (self.action is not None) + (self.fault is not None) + self.forfeit != 1:
            message = "a reply is an action, a fault or a forfeit"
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

    reason: str | None


class Stop(InputModel):
    """Stop the match, and ask for the score of the position as it stands."""

    call: Literal["stop"] = "stop"


type Command = Annotated[Describe | Start | Step | Refuse | Stop, Field(discriminator="call")]


class Request(InputModel):
    """A player who must act now.

    Attributes:
        seat: The player.
        phase: What the player is asked for.
        observation: What the player sees.
        legal: What the player may do.
        default: A safe action, if there is one.
    """

    seat: Seat
    phase: Text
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

    kind: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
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


def explain(error: ValidationError) -> str:
    """Say what is wrong with data, without quoting it.

    Args:
        error: What pydantic found.

    Returns:
        The place and the problem, for up to three problems.
    """
    parts: list[str] = []
    for detail in error.errors(include_url=False, include_context=False, include_input=False)[:3]:
        place = ".".join(str(part) for part in detail["loc"])
        problem = detail["msg"].removeprefix("Value error, ")
        parts.append(f"{place}: {problem}" if place else problem)
    return "; ".join(parts)


def _require(condition: bool, message: str) -> None:  # noqa: FBT001  # reason: it reads like an assertion
    if not condition:
        raise GameError(message)


@final
class Host:
    """Runs one match of a game for the match runner, and checks everything that the game sends.

    A game may be faulty or hostile. Whatever it sends is checked here before anybody else sees it,
    and a failure is a `GameError`.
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
        self._out: set[int] = set()
        self._players = 0
        self._running = False
        self.description: Description = self._ask(Describe(config=config), Description)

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
            GameError: If the game fails.
        """
        legal = self._pending[seat].legal
        if (found := violation(action, legal)) is not None:
            return found
        if not any(rule.free and rule.kind == action["kind"] for rule in legal):
            return None
        reason = self._ask(Refuse(seat=seat, action=action), Verdict).reason
        if reason is None:
            return None
        # The text comes from a game, and goes to a bot and into logs.
        return Violation("refused", None, json.dumps(reason)[1:-1][:_MAX_REASON])

    def step(self, replies: Sequence[Reply]) -> Position:
        """Play one step.

        Args:
            replies: One reply for each request. `problem` has found nothing wrong with the actions.

        Returns:
            The new position.

        Raises:
            GameError: If the game fails or sends something wrong.
            ValueError: If the replies do not match the requests, or have a fault that this game
                does not handle.
        """
        if sorted(reply.seat for reply in replies) != sorted(self._pending):
            message = "a step needs one reply for each request"
            raise ValueError(message)
        if not self.description.handles_faults and any(reply.fault for reply in replies):
            message = f"{self.description.name} does not handle faults"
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
        if not self._running:
            message = "no match is running"
            raise RuntimeError(message)
        outcome = self._ask(Stop(), Outcome)
        self._check_outcome(outcome)
        self._running = False
        self._pending = {}
        return outcome

    def _ask[T: InputModel](self, command: Command, answer: type[T]) -> T:
        data = self._exchange(command.model_dump_json().encode())
        try:
            return answer.model_validate_json(data)
        except ValidationError as error:
            message = f"the game sent a wrong answer to {command.call}: {explain(error)}"
            raise GameError(message) from None

    def _accept(self, command: Start | Step) -> Position:
        self._running = False
        self._pending = {}
        data = self._exchange(command.model_dump_json().encode())
        limit = self.description.max_bytes
        _require(len(data) <= limit, f"the game sent {len(data)} bytes, and its limit is {limit}")
        # Many small values need far more memory than their text, and a replay limits them as well.
        values = sum(map(data.count, (b",", b"[", b"{")))
        _require(values <= MAX_VALUES // 2, f"the game sent more than {MAX_VALUES // 2} values")
        try:
            position = Position.model_validate_json(data)
        except ValidationError as error:
            message = f"the game sent a wrong position: {explain(error)}"
            raise GameError(message) from None
        self._check(position)
        self._pending = {request.seat: request for request in position.requests}
        self._running = not position.over
        return position

    def _check(self, position: Position) -> None:
        """Check what the types alone cannot say."""
        seats = [request.seat for request in position.requests]
        _require(seats == sorted(set(seats)), "a player was asked twice in one step")
        _require(
            all(seat < self._players for seat in seats), "a player who does not exist was asked"
        )
        _require(self._out.isdisjoint(seats), "a player who forfeited was asked to act")
        _require(
            bool(seats) != position.over, "somebody must act until the game is over, not after"
        )
        _require((position.outcome is not None) == position.over, "a result comes only at the end")
        for request in position.requests:
            if request.default is not None:
                wrong = violation(request.default, request.legal)
                _require(wrong is None, f"player {request.seat}'s default action is not legal")
        try:
            check(position.state, self._players)
            for event in position.events:
                check(event.payload, self._players)
        except ValueError as error:
            message = f"a hidden value is marked wrongly: {error}"
            raise GameError(message) from None
        told = [seat for event in position.events for seat in event.visible_to or ()]
        _require(all(seat < self._players for seat in told), "an event is for an unknown player")
        if position.outcome is not None:
            self._check_outcome(position.outcome)

    def _check_outcome(self, outcome: Outcome) -> None:
        _require(len(outcome.scores) == self._players, "the result needs one score for each player")
        _require(self._out <= set(outcome.forfeits), "the result leaves out a player who forfeited")


COMMANDS: TypeAdapter[Command] = TypeAdapter(Command)
"""Reads a command, for the game's side."""
