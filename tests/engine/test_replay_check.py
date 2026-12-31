"""Replaying a match checks that its records agree with one another."""

import io
from dataclasses import replace

import pytest
from scripted import good
from test_match import Fails, Kept, Turns, play, says, slow, starts

from ergodiac.core.env import Outcome
from ergodiac.core.local import connect
from ergodiac.core.replay import Replay
from ergodiac.core.replay_file import read_replay, write_replay
from ergodiac.engine.match import RerunError, play_again


@pytest.fixture
def replay():
    return play(Turns, slow({1: 101})).replay


def check(replay: Replay, game: type[Turns] = Turns) -> str | None:
    """Read the altered records as a complete file before checking their meaning."""
    file = Kept()
    write_replay(replay, file)
    saved = read_replay(io.BytesIO(file.data))
    assert saved.verdict == "complete"
    return play_again(saved, connect(game))


@pytest.mark.parametrize("status", ["completed", "void"])
def test_a_match_without_a_deal_cannot_be_completed_or_have_an_outcome(replay, status):
    assert replay.result is not None
    result = replay.result.model_copy(
        update={"status": status, "outcome": replay.result.outcome if status == "void" else None}
    )
    assert check(replace(replay, steps=(), result=result)) is not None


@pytest.mark.parametrize("change", [{"algorithm": "unknown"}, {"algorithm_version": 42}])
def test_a_replay_needs_a_known_random_algorithm_and_version(replay, change):
    assert replay.header is not None
    random = replay.header.random.model_copy(update=change)
    header = replay.header.model_copy(update={"random": random})
    with pytest.raises(RerunError, match="random"):
        _ = check(replace(replay, header=header))


@pytest.mark.parametrize(
    ("step_number", "request_id", "answer_id"),
    [(0, 50, 1), (0, 50, 50), (1, 1, 1), (0, 1, 50), (12, 50, None)],
)
def test_requests_and_answers_are_numbered_in_order(replay, step_number, request_id, answer_id):
    steps = list(replay.steps)
    request_step = steps[step_number]
    [request] = request_step.requests
    steps[step_number] = request_step.model_copy(
        update={"requests": (request.model_copy(update={"request_id": request_id}),)}
    )
    if answer_id is not None:
        answered_step = steps[step_number + 1]
        [answer] = answered_step.actions
        steps[step_number + 1] = answered_step.model_copy(
            update={"actions": (answer.model_copy(update={"request_id": answer_id}),)}
        )
    assert "request" in (check(replace(replay, steps=tuple(steps))) or "")


@pytest.mark.parametrize("stopped", [None, "step_limit", "replay_full", "unknown"])
def test_a_cut_short_match_needs_a_reason_that_fits(replay, stopped):
    assert replay.result is not None
    # Turns gives the same outcome before the limit as at the limit.
    result = replay.result.model_copy(update={"stopped": stopped})
    assert replay.steps[1].over is False
    assert check(replace(replay, steps=replay.steps[:2], result=result)) is not None


class HandlesFaults(Turns):
    properties = Turns.properties.model_copy(update={"handles_faults": True})


@pytest.mark.parametrize(
    ("game", "step_number", "action"),
    [
        (Turns, 1, {"kind": "go", "n": 1}),
        (HandlesFaults, 1, {"kind": "go", "n": 0}),
        (HandlesFaults, 2, None),
    ],
)
def test_recorded_actions_agree_with_their_status(game, step_number, action):
    replay = play(game, slow({1: 101})).replay
    steps = list(replay.steps)
    step = steps[step_number]
    [answer] = step.actions
    steps[step_number] = step.model_copy(
        update={"actions": (answer.model_copy(update={"action": action}),)}
    )
    assert "action" in (check(replace(replay, steps=tuple(steps)), game) or "")


@pytest.mark.parametrize("code", [None, "timeout"])
def test_relabelling_an_ok_default_action_as_a_timeout(replay, code):
    # This good answer happened to choose the default. Only the missing code gives it away.
    steps = list(replay.steps)
    step = steps[2]
    [answer] = step.actions
    steps[2] = step.model_copy(
        update={"actions": (answer.model_copy(update={"status": "timeout", "code": code}),)}
    )
    difference = check(replace(replay, steps=tuple(steps)))
    if code is None:
        assert "code" in (difference or "")
    else:
        assert difference is None


class FillsReplay(Turns):
    properties = Turns.properties.model_copy(update={"max_steps": 200})

    def state(self):
        # A replay counts brackets inside strings too.
        return {**super().state(), "text": "[" * 95_000}


class Finishes(Turns):
    def is_over(self):
        return self.turns == 2

    def outcome(self):
        return Outcome(scores=(0,), reason="finished")


@pytest.mark.parametrize(
    "ending",
    ["completed", "stopped", "forfeit", "no_deal", "void", "crash", "late", "busy", "full"],
)
def test_replay_accepts_engine_endings(ending):
    game, bot = {
        "completed": (Finishes, good),
        "stopped": (Turns, good),
        "forfeit": (Turns, slow({1: 101})),
        "no_deal": (Turns, starts((1, "exited"))),
        "void": (Fails, good),
        "crash": (Turns, says({2: ["exited"]})),
        "late": (Turns, slow({1: 101})),
        "busy": (Turns, slow({1: 250})),
        "full": (FillsReplay, good),
    }[ending]
    rules = {"handles_faults": True} if ending in {"crash", "busy"} else None
    played = play(game, bot, about=rules, failures=1 if ending == "forfeit" else 3)
    if ending == "completed":
        assert played.result.status == "completed"
        assert played.replay.steps[-1].over
    elif ending == "stopped":
        assert played.result.stopped == "step_limit"
    elif ending == "forfeit":
        assert played.statuses() == ["forfeit:timeout"]
    elif ending == "no_deal":
        assert played.result.status == "void"
        assert not played.replay.steps
    elif ending == "void":
        assert played.result.status == "void"
        assert played.result.last_actions
    elif ending == "crash":
        assert played.statuses()[:3] == ["ok", "crash", "crash"]
    elif ending == "late":
        assert played.statuses()[:2] == ["timeout", "ok"]
    elif ending == "busy":
        assert played.statuses()[:3] == ["timeout", "timeout", "ok"]
        assert played.replay.steps[2].actions[0].busy is True
    else:
        assert played.result.stopped == "replay_full"
