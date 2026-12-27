"""Playing a match again from its replay, without the bots."""

import json

from pydantic_core import to_jsonable_python

from ergodiac.core.boundary import GameError, Host, Position, Reply
from ergodiac.core.replay import ActionRecord, Replay, Step
from ergodiac.core.seeds import MasterSeed

__all__ = ["RerunError", "play_again"]


class RerunError(ValueError):
    """This replay cannot be played again."""


def _reply(record: ActionRecord) -> Reply:
    if record.status == "forfeit":
        return Reply(seat=record.seat, forfeit=True)
    if record.action is not None:
        return Reply(seat=record.seat, action=record.action)
    return Reply(seat=record.seat, fault=record.status, busy=bool(record.busy))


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
        The first difference, or None if everything is the same. After a difference, the game has
        changed since, or it depends on something besides its settings, its seed and the replies.

    Raises:
        RerunError: If the replay lacks something, or is of another game or other rules.
    """
    header, result, seeds = replay.header, replay.result, replay.seeds
    about = host.description
    if header is None or result is None or seeds is None or replay.verdict != "complete":
        message = "only a complete replay with its seed can be played again"
        raise RerunError(message)
    if (header.game.name, header.game.rules_version) != (about.name, about.rules_version):
        message = "the replay is of another game, or of another version of the rules"
        raise RerunError(message)
    if _differ(header.config, about.config):
        message = "the replay has other settings"
        raise RerunError(message)
    if not replay.steps:
        return None  # The match was called off before the deal.
    try:
        position = host.start(len(header.players), MasterSeed(seeds.master_seed).game_seed())
        for step in replay.steps:
            if step.step > 0:
                position = host.step([_reply(record) for record in step.actions])
            if (difference := _difference(position, step)) is not None:
                return difference
        if result.outcome is None:
            return None  # The match was void, so there is nothing more to compare.
        outcome = position.outcome or host.stop()
    except (GameError, ValueError, RuntimeError) as error:
        return f"the game does not accept what the replay holds: {error}"
    return "the result is another" if _differ(outcome, result.outcome) else None
