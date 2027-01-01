"""The records of a replay, and the copy of a replay that others may see.

The format is in `specs/replay/README.md`. `ergodiac.core.replay_file` reads and writes it.

Names that a newer version may add to, such as a status, are plain text here. An older reader can
then still show the rest of the match.
"""

from dataclasses import dataclass, field
from typing import Annotated, Literal, Self

from pydantic import AfterValidator, Field, JsonValue, model_validator

from ergodiac.core.clock import ClockRecord
from ergodiac.core.hidden import check, mask
from ergodiac.core.hidden import reveal as reveal_all
from ergodiac.core.legal import LegalAction
from ergodiac.core.models import Hash, OutputModel, PlainObject, Seat, check_json
from ergodiac.core.outcome import Outcome
from ergodiac.core.rng import Draw

__all__ = [
    "ActionRecord",
    "Audience",
    "BotRecord",
    "DrawRecord",
    "EventRecord",
    "Fault",
    "Footer",
    "GameRecord",
    "Header",
    "RandomRecord",
    "Record",
    "Replay",
    "ReplayError",
    "RequestRecord",
    "Result",
    "Seeds",
    "Step",
    "publish",
]

type Name = Annotated[str, Field(min_length=1, max_length=200)]
type Count = Annotated[int, Field(ge=0)]
_STATUSES = "Known: ok, timeout, invalid, error, crash, protocol, limit_exceeded, forfeit."


def _check_legal(legal: tuple[LegalAction, ...]) -> tuple[LegalAction, ...]:
    # Only the state and events are masked, so a marker in an option would be published as it is.
    for action in legal:
        _ = check_json(action.model_dump(mode="json"), plain=True)
    return legal


type Legal = Annotated[tuple[LegalAction, ...], AfterValidator(_check_legal)]


def _is_none(value: object) -> bool:
    # An optional field is left out of the file when it is None. Other fields are always written.
    return value is None


class ReplayError(ValueError):
    """A replay cannot be read, written or published."""


class GameRecord(OutputModel):
    """Which game was played.

    Attributes:
        name: The game's name.
        version: The version of the game's package.
        rules_version: The version of the rules. They may change during an event.
        package_hash: A hash of the game's package. If it changes and `rules_version` does not,
            somebody may have forgotten to change the version.
    """

    name: Name
    version: Name
    rules_version: Annotated[int, Field(ge=1)]
    package_hash: Hash | None = Field(default=None, exclude_if=_is_none)


class BotRecord(OutputModel):
    """The bot in one seat.

    Attributes:
        name: The bot's name.
        version_hash: The hash of the version that played.
    """

    name: Name
    version_hash: Hash


class RandomRecord(OutputModel):
    """How random values were made. The seed is not here: see `Seeds`.

    Attributes:
        algorithm: The algorithm's name.
        algorithm_version: The algorithm's version.
    """

    algorithm: Name
    algorithm_version: int


class Audience(OutputModel):
    """Who a copy of a replay is for.

    Attributes:
        kind: The organiser has the full copy.
        seat: The player, if the copy is for one.
    """

    kind: Annotated[Name, Field(description="Known: organiser, spectator, player.")]
    seat: Seat | None = Field(default=None, exclude_if=_is_none)

    @model_validator(mode="after")
    def _check(self) -> Self:
        if (self.kind == "player") != (self.seat is not None):
            message = "an audience has a seat if it is a player, and only then"
            raise ValueError(message)
        return self


class Header(OutputModel):
    """The first record. It says what was played, by whom and how.

    Attributes:
        type: The record's name.
        format: The name of this format.
        format_version: Changes when an older reader would misread the file.
        match_id: The match's identifier.
        created_at: When the match started, in UTC.
        engine_version: The version of Ergodiac that ran the match.
        protocol: The version of the bot protocol.
        game: The game.
        config: The game's settings.
        players: The bots, in seat order.
        clock: The time limits.
        random: The random number algorithm.
        audience: Who this copy is for.
        revealed: Whether hidden values were unwrapped for a published copy.
        derived_from: For a published copy, the `sha256` in the footer of the full replay.
        frame_encoding: How a step holds the state. `full` means all of it, every time.
        ranked: Whether the match counts for a ranking.
        parallel_matches: How many matches ran at once on the machine.
        pinned: Whether each bot had its own processor cores.
        supervisor: How the bots were run. It is published, so it must hold nothing private.
    """

    type: Literal["header"] = "header"
    format: Literal["ergodiac-replay"] = "ergodiac-replay"
    format_version: Literal[1] = 1
    match_id: Name
    created_at: Annotated[
        str,
        Field(
            pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,9})?Z$",
            description="An RFC 3339 time in UTC, which ends in Z.",
        ),
    ]
    engine_version: Name
    protocol: int
    game: GameRecord
    config: PlainObject
    players: Annotated[tuple[BotRecord, ...], Field(min_length=1)]
    clock: ClockRecord
    random: RandomRecord
    audience: Audience = Audience(kind="organiser")
    revealed: bool = False
    derived_from: Hash | None = Field(default=None, exclude_if=_is_none)
    frame_encoding: Literal["full"] = "full"
    ranked: bool
    parallel_matches: Annotated[int, Field(ge=1)] | None = Field(default=None, exclude_if=_is_none)
    pinned: bool | None = Field(default=None, exclude_if=_is_none)
    supervisor: PlainObject | None = Field(default=None, exclude_if=_is_none)


class ActionRecord(OutputModel):
    """What one player did in answer to a request.

    Attributes:
        seat: The player.
        request_id: The request that was answered.
        status: How it went.
        action: The action that the game applied, or None if there was none or it is withheld.
        code: The error code, if something went wrong.
        reason: The explanation that the bot was given.
        busy: Whether the bot was still busy with an earlier request when it was asked. Only a game
            that handles faults is told, so only its replays say it.
        wall_ns: The time that passed.
        cpu_ns: The time that the bot spent computing.
    """

    seat: Seat
    request_id: int
    status: Annotated[
        Name,
        Field(description=_STATUSES),
    ]
    action: PlainObject | None
    code: str | None = Field(default=None, exclude_if=_is_none)
    reason: str | None = Field(default=None, exclude_if=_is_none)
    busy: bool | None = Field(default=None, exclude_if=_is_none)
    wall_ns: Count | None = Field(default=None, exclude_if=_is_none)
    cpu_ns: Count | None = Field(default=None, exclude_if=_is_none)


class EventRecord(OutputModel):
    """Something that happened in the game.

    Attributes:
        kind: The event's name.
        payload: The details, which may hold markers for hidden values.
        visible_to: The seats that saw it, or None if everybody did. It has no default, so that a
            private event can never be taken for a public one by mistake.
    """

    kind: Name
    payload: JsonValue
    visible_to: tuple[Seat, ...] | None


class DrawRecord(OutputModel):
    """One random draw. The operations are in `specs/random/README.md`.

    Attributes:
        stream: The stream's name.
        op: The operation.
        args: The numbers that describe the call.
        value: The result.
    """

    stream: Name
    op: Annotated[Name, Field(description="Known: random, randint, choice, shuffle, sample")]
    args: tuple[int, ...]
    value: int | float | tuple[int, ...]

    @classmethod
    def of(cls, draw: Draw) -> Self:
        """Copy a draw into a record.

        Args:
            draw: The draw.

        Returns:
            The record.
        """
        return cls(stream=draw.stream, op=draw.op, args=draw.args, value=draw.value)


class RequestRecord(OutputModel):
    """A question that a player must answer next.

    Attributes:
        request_id: The request's number, counted for each player alone.
        seat: The player.
        phase: What the player is deciding.
        legal: The legal actions. Left out if they are withheld from this audience.
        observation: What the bot was sent. Kept only for debugging, because it is large.
    """

    request_id: int
    seat: Seat
    phase: Name
    legal: Legal | None = Field(default=None, exclude_if=_is_none)
    observation: JsonValue | None = Field(default=None, exclude_if=_is_none)


class Step(OutputModel):
    """The match after one round of actions.

    Attributes:
        type: The record's name.
        step: The step's number. Step 0 is the state after the deal.
        actions: What the players did since the last step.
        events: What happened, in order.
        draws: The random draws, in order.
        state: The whole state, with markers around hidden values.
        requests: Who must act next.
        over: Whether the game has ended.
        debug: Messages from the game to the organiser.
    """

    type: Literal["step"] = "step"
    step: Count
    actions: tuple[ActionRecord, ...] = ()
    events: tuple[EventRecord, ...] = ()
    draws: tuple[DrawRecord, ...] = ()
    state: JsonValue
    requests: tuple[RequestRecord, ...] = ()
    over: bool
    debug: JsonValue | None = Field(default=None, exclude_if=_is_none)


class Fault(OutputModel):
    """Something that went wrong, and who caused it.

    Attributes:
        seat: The player whose bot caused it, or None if no bot did.
        code: What went wrong, such as `crash`.
        step: The last step before it, if there was one.
    """

    seat: Seat | None
    code: Name
    step: Count | None = Field(default=None, exclude_if=_is_none)


class Result(OutputModel):
    """How the match ended.

    Attributes:
        type: The record's name.
        status: Whether the match counts.
        outcome: What the game reported, or None if it reported nothing.
        faults: What went wrong and changed the course of the match.
        notes: Messages for the organiser.
        stopped: Why the match was stopped early, if it was.
        last_actions: If the game failed, what it was sent last. Without this, nobody could repeat
            the failure, because the step was never finished.
    """

    type: Literal["result"] = "result"
    status: Annotated[Name, Field(description="Known: completed, void.")]
    outcome: Outcome | None
    faults: tuple[Fault, ...] = ()
    notes: tuple[str, ...] = ()
    stopped: Annotated[Name, Field(description="Known: step_limit, replay_full.")] | None = Field(
        default=None, exclude_if=_is_none
    )
    last_actions: tuple[ActionRecord, ...] | None = Field(default=None, exclude_if=_is_none)


class Seeds(OutputModel):
    """The seed that every random value came from. It comes only after the result.

    Attributes:
        type: The record's name.
        master_seed: The seed, as 64 hexadecimal digits.
    """

    type: Literal["seeds"] = "seeds"
    master_seed: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$", repr=False)]


class Footer(OutputModel):
    """The last record, which shows that the file is whole.

    Attributes:
        type: The record's name.
        records: The number of lines before this one.
        sha256: The hash of every byte before this line.
    """

    type: Literal["footer"] = "footer"
    records: Count
    sha256: Hash


type Record = Annotated[Header | Step | Result | Seeds | Footer, Field(discriminator="type")]


@dataclass(frozen=True, slots=True)
class Replay:
    """The records of one match, without the footer.

    Attributes:
        header: The header, or None if the file was cut off or damaged before the end of it.
        steps: The steps, in order.
        result: The result, if the match had ended.
        seeds: The seeds, if they are included.
        verdict: `complete` if the file is whole and its hash is right, `incomplete` if the end is
            missing, as in a live match, and `damaged` if something is wrong. The records before
            the damage are kept.
        problem: What is wrong, if the file is damaged.
        sha256: The hash in the footer, if the file is complete.
    """

    header: Header | None
    steps: tuple[Step, ...] = ()
    result: Result | None = None
    seeds: Seeds | None = None
    verdict: Literal["complete", "incomplete", "damaged"] = "incomplete"
    problem: str | None = None
    sha256: str | None = None
    # Uncompressed bytes and values in the original header and steps.
    _record_size: tuple[int, int] | None = field(
        default=None, init=False, repr=False, compare=False
    )


def _publish_step(step: Step, seat: int | None, players: int, *, reveal: bool) -> Step:
    def show(value: JsonValue) -> JsonValue:
        check(value, players)
        return reveal_all(value) if reveal else mask(value, seat)

    def action(record: ActionRecord) -> ActionRecord:
        update: dict[str, object] = {"wall_ns": None, "cpu_ns": None}
        if not reveal and record.seat != seat:
            # The reason can quote the action.
            update |= {"action": None, "reason": None}
        return record.model_copy(update=update)

    def request(record: RequestRecord) -> RequestRecord:
        legal = record.legal if reveal or record.seat == seat else None
        return record.model_copy(update={"observation": None, "legal": legal})

    events: list[EventRecord] = []
    for event in step.events:
        # Check every payload, so that bad data fails for every viewer.
        payload = show(event.payload)
        seats = event.visible_to
        if not reveal and seats is not None:
            if seat is None or seat not in seats:
                continue
            # A player is not told who else saw a private event.
            seats = (seat,)
        events.append(event.model_copy(update={"payload": payload, "visible_to": seats}))
    return step.model_copy(
        update={
            "actions": tuple(action(record) for record in step.actions),
            "events": tuple(events),
            "draws": (),
            "state": show(step.state),
            "requests": tuple(request(record) for record in step.requests),
            "debug": None,
        }
    )


def _check_published(record: Header | Step | Result) -> None:
    """Check that no marker is left anywhere, in case a field was not masked."""
    left: list[JsonValue] = [record.model_dump(mode="json")]
    while left:
        value = left.pop()
        if isinstance(value, list):
            left.extend(value)
        elif isinstance(value, dict):
            if any(key.startswith("$") and key != "$redacted" for key in value):
                message = f"the {record.type} record still holds a marker after masking"
                raise ReplayError(message)
            left.extend(value.values())


def publish(replay: Replay, audience: Audience, *, reveal: bool, seeds: bool) -> Replay:
    """Make the copy of a replay that a spectator or a player may see.

    Draws, debug messages, observations and timings are always dropped.

    Args:
        replay: The organiser's copy. It may be incomplete, but not damaged.
        audience: Who the copy is for.
        reveal: Whether to show every hidden value, private event and action. The replay must have a
            result, because a match that is still running is never revealed.
        seeds: Whether to include the seeds. They are included only if `reveal` is true as well,
            because they reveal everything.

    Returns:
        The copy.

    Raises:
        ReplayError: If the replay is damaged or already published, if it has no result and `reveal`
            is true, if the audience is not a spectator or a player in the match, or if a marker is
            left where none is allowed.
        ValueError: If a marker for a hidden value is malformed.
    """
    header = replay.header
    if header is None or replay.verdict == "damaged" or header.audience.kind != "organiser":
        message = "only an undamaged organiser's copy can be published"
        raise ReplayError(message)
    if reveal and replay.result is None:
        message = "a match without a result may still be running, so it cannot be revealed"
        raise ReplayError(message)
    seat = audience.seat
    players = len(header.players)
    if audience.kind not in {"spectator", "player"} or (seat is not None and seat >= players):
        message = "a copy is for a spectator or for a player in the match"
        raise ReplayError(message)

    # Without a seed in it, the full file may be guessable. Its hash would then confirm a guess.
    source = None if replay.seeds is None else replay.sha256
    result = replay.result
    if result is not None:
        dropped = {"last_actions": None} if reveal else {"last_actions": None, "notes": ()}
        result = result.model_copy(update=dropped)
    header = header.model_copy(
        update={"audience": audience, "revealed": reveal, "derived_from": source}
    )
    steps = tuple(_publish_step(step, seat, players, reveal=reveal) for step in replay.steps)
    for record in (header, *steps, *([] if result is None else [result])):
        _check_published(record)
    return Replay(
        header=header,
        steps=steps,
        result=result,
        seeds=replay.seeds if reveal and seeds else None,
        verdict=replay.verdict,
    )
