"""Playing a match again from its replay, without the bots."""

import json
from collections import Counter
from dataclasses import dataclass
from typing import Final

from pydantic_core import to_jsonable_python

from ergodiac.core.boundary import GameError, Host, Position, Reply, Request
from ergodiac.core.replay import ActionRecord, Header, Replay, Result, Step
from ergodiac.core.replay_file import MAX_STEP_VALUES, MAX_STEPS
from ergodiac.core.seeds import ALGORITHM, ALGORITHM_VERSION, MasterSeed
from ergodiac.engine.match.room import Room, Size

__all__ = ["RerunError", "play_again"]


class RerunError(ValueError):
    """This replay cannot be played again."""


_FAILURE_CODES: Final = {
    "timeout": {"timeout"},
    "invalid": {
        "unknown_kind",
        "unknown_field",
        "missing_field",
        "bad_value",
        "refused",
        "too_large",
    },
    "error": {"error"},
    "protocol": {
        "too_long",
        "not_utf8",
        "not_json",
        "duplicate_key",
        "bad_number",
        "bad_text",
        "too_deep",
        "not_a_message",
        "not_asked_for",
    },
    "crash": {"crash"},
    "limit_exceeded": {"limit_exceeded"},
}
_TERMINAL_FAILURES: Final = {"crash", "limit_exceeded"}


class _ReplayRecordError(ValueError):
    """The records disagree before they are sent to the game."""


def _reply(record: ActionRecord, request: Request, *, handles_faults: bool, step: int) -> Reply:
    where = f"step {step}, player {record.seat}, request {record.request_id}"
    status, code, action = record.status, record.code, record.action
    if record.busy is not None and (not handles_faults or status in {"ok", "forfeit"}):
        raise _ReplayRecordError(f"{where} cannot have a busy flag")
    if status == "ok":
        if code is not None:
            raise _ReplayRecordError(f"{where} has a code on a good answer")
        if action is None:
            raise _ReplayRecordError(f"{where} is missing the action of a good answer")
        return Reply(seat=record.seat, action=action)
    if status == "forfeit":
        _check_forfeit(record, handles_faults=handles_faults, where=where)
        return Reply(seat=record.seat, forfeit=True)
    if code not in _FAILURE_CODES.get(status, ()):
        raise _ReplayRecordError(f"{where} has an inconsistent code for status {status}")
    if handles_faults:
        if action is not None:
            raise _ReplayRecordError(f"{where} gives an action to a game that handles the fault")
        return Reply(seat=record.seat, fault=status, busy=bool(record.busy))
    if status in _TERMINAL_FAILURES:
        raise _ReplayRecordError(f"{where} must forfeit after {status}")
    if request.default is None or _differ(action, request.default):
        raise _ReplayRecordError(f"{where} does not give the default action")
    return Reply(seat=record.seat, action=request.default)


def _check_forfeit(record: ActionRecord, *, handles_faults: bool, where: str) -> None:
    if handles_faults:
        raise _ReplayRecordError(f"{where} records a forfeit in a game that handles faults")
    if record.action is not None:
        raise _ReplayRecordError(f"{where} gives an action with a forfeit")
    if record.code not in _FAILURE_CODES:
        raise _ReplayRecordError(f"{where} gives a forfeit without a valid failure code")


def _replies(
    actions: tuple[ActionRecord, ...],
    position: Position,
    numbers: dict[int, int],
    *,
    handles_faults: bool,
    step: int,
) -> list[Reply]:
    seen: set[int] = set()
    requests = {request.seat: request for request in position.requests}
    replies: list[Reply] = []
    for record in actions:
        seat = record.seat
        if seat in seen or record.request_id != numbers.get(seat):
            where = f"step {step}, player {seat}"
            raise _ReplayRecordError(
                f"{where} has an unexpected answer to request {record.request_id}"
            )
        replies.append(_reply(record, requests[seat], handles_faults=handles_faults, step=step))
        seen.add(seat)
    if missing := numbers.keys() - seen:
        seat = min(missing)
        raise _ReplayRecordError(
            f"step {step}, player {seat} is missing the answer to request {numbers[seat]}"
        )
    return replies


@dataclass(frozen=True, slots=True)
class _Budget:
    bytes_left: int
    values_left: int


def _has_room(replay: Replay, header: Header, position: Position, host: Host) -> bool:
    size = replay._record_size  # pyright: ignore[reportPrivateUsage]  # reason: reruns need the reader's private counts
    if size is None:
        total = Size(0, 0)
        for record in (header, *replay.steps):
            total += Size.of(record.model_dump(mode="json"))
        size = total.size + 1 + len(replay.steps), total.values
    budget = _Budget(MAX_STEPS - size[0], MAX_STEP_VALUES - size[1])
    room = Room(budget, len(header.players), host.description.max_bytes)
    for step in replay.steps:
        room.add(step.actions)
    return room.has_step(position.requests)


def _check_stop(
    header: Header, result: Result, replay: Replay, position: Position, host: Host
) -> str | None:
    last = replay.steps[-1]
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
        return (
            "the match stopped for a full replay with room for another step"
            if _has_room(replay, header, position, host)
            else None
        )
    return "the result gives an unknown reason for stopping early"


type _Forfeit = tuple[int, int, str]


def _check_faults(
    result: Result, expected: Counter[_Forfeit], last: Step, *, handles_faults: bool
) -> None:
    found: Counter[_Forfeit] = Counter()
    for fault in result.faults:
        if fault.seat is None:
            if result.status == "completed":
                raise _ReplayRecordError(f"the completed result has a blameless {fault.code} fault")
            continue
        if fault.step is None:
            raise _ReplayRecordError(
                f"the result has a {fault.code} fault for player {fault.seat} with no step"
            )
        found[fault.step, fault.seat, fault.code] += 1
    for step, seat, code in expected - found:
        raise _ReplayRecordError(
            f"the result lacks the {code} forfeit fault for step {step}, player {seat}"
        )

    # A host fault may leave the final replies unwritten even after judging them.
    host_fault = any(fault.seat is None and fault.code == "host_fault" for fault in result.faults)
    unrecorded: set[int] = (
        {request.seat for request in last.requests}
        if result.status == "void"
        and host_fault
        and result.last_actions is None
        and not handles_faults
        else set()
    )
    for (step, seat, code), count in (found - expected).items():
        if step != last.step or seat not in unrecorded or code not in _FAILURE_CODES or count != 1:
            raise _ReplayRecordError(
                f"the result has an unmatched {code} fault for step {step}, player {seat}"
            )
        unrecorded.remove(seat)


def _remember_forfeits(
    actions: tuple[ActionRecord, ...], step: int, expected: Counter[_Forfeit]
) -> None:
    for record in actions:
        if record.status == "forfeit" and record.code is not None:
            expected[step, record.seat, record.code] += 1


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
    if result.status not in {"completed", "void"}:
        message = f"the replay has an unknown result status: {result.status}"
        raise RerunError(message)
    if not replay.steps:
        if result.status != "void" or result.outcome is not None or result.stopped is not None:
            return "the result does not fit a match called off before the deal"
        return None
    if result.status != ("void" if result.outcome is None else "completed"):
        return "the result status does not match its outcome"
    try:
        position = host.start(len(header.players), MasterSeed(seeds.master_seed).game_seed())
        return _compare_steps(replay, position, host, header, result)
    except _ReplayRecordError as error:
        return str(error)
    except (GameError, ValueError, RuntimeError) as error:
        return f"the game does not accept what the replay holds: {error}"


def _compare_steps(
    replay: Replay, position: Position, host: Host, header: Header, result: Result
) -> str | None:
    steps = replay.steps
    if steps[0].actions:
        seat = steps[0].actions[0].seat
        return f"step 0, player {seat} has an answer before the first request"
    counts: dict[int, int] = {}
    numbers: dict[int, int] = {}
    forfeits: Counter[_Forfeit] = Counter()
    handles_faults = host.description.handles_faults
    for step in steps:
        if step.step > 0:
            replies = _replies(
                step.actions, position, numbers, handles_faults=handles_faults, step=step.step - 1
            )
            _remember_forfeits(step.actions, step.step - 1, forfeits)
            position = host.step(replies)
        if (difference := _difference(position, step)) is not None:
            return difference
        numbers = {}
        for request in step.requests:
            number = counts.get(request.seat, 0) + 1
            if request.request_id != number:
                return f"step {step.step} has another request number for player {request.seat}"
            counts[request.seat] = numbers[request.seat] = number
    if result.last_actions is not None and result.status == "completed":
        raise _ReplayRecordError("the completed result has last_actions")
    last = steps[-1]
    if result.last_actions:
        _ = _replies(
            result.last_actions, position, numbers, handles_faults=handles_faults, step=last.step
        )
        _remember_forfeits(result.last_actions, last.step, forfeits)
    _check_faults(result, forfeits, last, handles_faults=handles_faults)
    if (difference := _check_stop(header, result, replay, position, host)) is not None:
        return difference
    if result.outcome is None:
        return None  # A void result has no game score to compare.
    outcome = position.outcome or host.stop()
    return "the result is another" if _differ(outcome, result.outcome) else None
