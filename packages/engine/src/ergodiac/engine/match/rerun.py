"""Playing a match again from its replay, without the bots."""

import io
import json
from collections.abc import Buffer
from typing import override

from pydantic_core import to_jsonable_python

from ergodiac.core.boundary import GameError, Host, Position, Reply, Request
from ergodiac.core.replay import ActionRecord, Header, Replay, Result, Step
from ergodiac.core.replay_file import ReplayWriter
from ergodiac.core.seeds import ALGORITHM, ALGORITHM_VERSION, MasterSeed
from ergodiac.engine.match.room import Room

__all__ = ["RerunError", "play_again"]


class RerunError(ValueError):
    """This replay cannot be played again."""


def _reply(record: ActionRecord, request: Request, *, handles_faults: bool) -> Reply:
    message = f"request {record.request_id} for player {record.seat} has an inconsistent action"
    if record.status == "forfeit":
        if record.action is not None:
            raise ValueError(message)
        return Reply(seat=record.seat, forfeit=True)
    if record.status == "ok":
        if record.action is None:
            raise ValueError(message)
        return Reply(seat=record.seat, action=record.action)
    if record.status == "timeout" and record.code != "timeout":
        message = (
            f"request {record.request_id} for player {record.seat} has an inconsistent timeout code"
        )
        raise ValueError(message)
    if handles_faults:
        if record.action is not None:
            raise ValueError(message)
        return Reply(seat=record.seat, fault=record.status, busy=bool(record.busy))
    if request.default is None or _differ(record.action, request.default):
        raise ValueError(message)
    return Reply(seat=record.seat, action=request.default)


def _replies(
    actions: tuple[ActionRecord, ...],
    position: Position,
    numbers: dict[int, int],
    *,
    handles_faults: bool,
) -> list[Reply]:
    if len(actions) != len(numbers) or {a.seat: a.request_id for a in actions} != numbers:
        message = "the answers do not match the requests of the previous step"
        raise ValueError(message)
    requests = {request.seat: request for request in position.requests}
    return [
        _reply(record, requests[record.seat], handles_faults=handles_faults) for record in actions
    ]


class _Discard(io.BytesIO):
    """Let the replay writer count bytes without keeping another copy of the file."""

    @override
    def write(self, buffer: Buffer, /) -> int:
        return memoryview(buffer).nbytes


def _check_stop(
    header: Header, result: Result, steps: tuple[Step, ...], position: Position, host: Host
) -> str | None:
    last = steps[-1]
    reason = result.stopped
    if reason is None:
        return (
            "the result gives no reason for stopping early"
            if not last.over and result.outcome is not None
            else None
        )
    if last.over:
        return "the result says the match stopped after the game was over"
    if reason == "step_limit":
        return (
            "the match stopped at a step other than the step limit"
            if last.step != host.description.max_steps
            else None
        )
    if reason == "replay_full":
        if last.step >= host.description.max_steps:
            return "the match stopped for a full replay at the step limit"
        with ReplayWriter(_Discard(), header) as writer:
            room = Room(writer, len(header.players), host.description.max_bytes)
            for step in steps:
                writer.write(step)
                room.add(step.actions)
            return (
                "the match stopped for a full replay with room for another step"
                if room.has_step(position.requests)
                else None
            )
    return "the result gives an unknown reason for stopping early"


def _differ(one: object, other: object) -> bool:
    """Compare as the replay writes it. For Python, `1`, `1.0` and `True` are equal."""

    def text(value: object) -> str:
        return json.dumps(to_jsonable_python(value), sort_keys=True)

    return text(one) != text(other)


def _difference(position: Position, step: Step) -> str | None:
    def told(source: Position | Step) -> list[object]:
        return [(event.kind, event.payload, event.visible_to) for event in source.events]

    def asked(source: Position | Step) -> list[object]:
        return [(request.seat, request.phase, request.legal) for request in source.requests]

    pairs: dict[str, tuple[object, object]] = {
        "state": (position.state, step.state),
        "events": (told(position), told(step)),
        "random draws": (position.draws, step.draws),
        "requests": (asked(position), asked(step)),
        "end": (position.over, step.over),
    }
    for name, (new, old) in pairs.items():
        if _differ(new, old):
            return (
                f"step {step.step} has another {name}"
                if name != "end"
                else (f"step {step.step} is the end in only one of the two")
            )
    return None


def play_again(replay: Replay, host: Host) -> str | None:
    """Play a match again, and compare every step with the replay.

    Args:
        replay: The organiser's copy, with the seed.
        host: The game with the settings in the replay's header, which has not started.

    Returns:
        The first inconsistency in the replay or difference from the rerun, or None if they agree.

    Raises:
        RerunError: If the replay cannot be rerun with this game and random algorithm.
    """
    header, result, seeds = replay.header, replay.result, replay.seeds
    about = host.description
    if header is None or result is None or seeds is None or replay.verdict != "complete":
        message = "only a complete replay with its seed can be played again"
        raise RerunError(message)
    if (header.random.algorithm, header.random.algorithm_version) != (ALGORITHM, ALGORITHM_VERSION):
        message = "the replay uses an unknown random algorithm or version"
        raise RerunError(message)
    if (header.game.name, header.game.rules_version) != (about.name, about.rules_version):
        message = "the replay is of another game, or of another version of the rules"
        raise RerunError(message)
    if _differ(header.config, about.config):
        message = "the replay has other settings"
        raise RerunError(message)
    if not replay.steps:
        if result.status != "void" or result.outcome is not None or result.stopped is not None:
            return "the result does not fit a match called off before the deal"
        return None
    if result.status != ("void" if result.outcome is None else "completed"):
        return "the result status does not match its outcome"
    try:
        position = host.start(len(header.players), MasterSeed(seeds.master_seed).game_seed())
        return _compare_steps(replay.steps, position, host, header, result)
    except (GameError, ValueError, RuntimeError) as error:
        return f"the game does not accept what the replay holds: {error}"


def _compare_steps(
    steps: tuple[Step, ...], position: Position, host: Host, header: Header, result: Result
) -> str | None:
    if steps[0].actions:
        return "there are answers before the first request"
    counts: dict[int, int] = {}
    numbers: dict[int, int] = {}
    for step in steps:
        if step.step > 0:
            replies = _replies(
                step.actions, position, numbers, handles_faults=host.description.handles_faults
            )
            position = host.step(replies)
        if (difference := _difference(position, step)) is not None:
            return difference
        numbers = {}
        for request in step.requests:
            number = counts.get(request.seat, 0) + 1
            if request.request_id != number:
                return f"step {step.step} has another request number for player {request.seat}"
            counts[request.seat] = numbers[request.seat] = number
    if result.last_actions:
        _ = _replies(
            result.last_actions, position, numbers, handles_faults=host.description.handles_faults
        )
    if (difference := _check_stop(header, result, steps, position, host)) is not None:
        return difference
    if result.outcome is None:
        return None  # A void result has no game score to compare.
    outcome = position.outcome or host.stop()
    return "the result is another" if _differ(outcome, result.outcome) else None
