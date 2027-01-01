"""Replaying a match checks that its records agree with one another."""

import hashlib
import io
import json
from dataclasses import replace

import pytest
from scripted import good
from test_match import Fails, Kept, Turns, play, says, slow, starts

from ergodiac.core.env import Outcome
from ergodiac.core.local import connect
from ergodiac.core.replay import Fault, Replay, ReplayError, Step
from ergodiac.core.replay_file import ReplayWriter, read_replay, write_replay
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


def test_a_full_replay_written_with_extra_fields_needs_its_engine_version(monkeypatch):
    dump = Step.model_dump

    def extended_dump(self, *args, **kwargs):
        data = dump(self, *args, **kwargs)
        if kwargs.get("mode") == "json":
            data["future_field"] = "[" * 3_000
        return data

    # Add the field while the engine writes each step. Let the reader and rerun see only
    # their usual fields. Only the newer writer knows why it ran out of room.
    with monkeypatch.context() as newer_writer:
        newer_writer.setattr(Step, "model_dump", extended_dump)
        newer_writer.setattr("test_match.play_again", lambda replay, host: None)
        played = play(FillsReplay, good)
    assert played.result.stopped == "replay_full"
    assert played.replay.header is not None
    header = played.replay.header.model_copy(update={"engine_version": "999.0"})
    foreign = replace(played.replay, header=header)
    with pytest.raises(RerunError, match=r"999\.0.*cannot tell whether it was full"):
        _ = check(foreign, FillsReplay)


@pytest.mark.parametrize(
    ("game", "ending", "change", "message"),
    [
        (Turns, "timeout", {"status": "crash", "code": "crash"}, "must forfeit"),
        (Turns, "timeout", {"status": "limit_exceeded", "code": "limit_exceeded"}, "must forfeit"),
        (Turns, "timeout", {"busy": False}, "busy flag"),
        (Turns, "ok", {"busy": True}, "busy flag"),
        (Turns, "ok", {"code": "ok"}, "good answer"),
        (HandlesFaults, "ok", {"busy": True}, "busy flag"),
        (HandlesFaults, "error", {"code": "timeout"}, "inconsistent code"),
        (HandlesFaults, "invalid", {"code": "not_utf8"}, "inconsistent code"),
        (HandlesFaults, "protocol", {"code": "bad_value"}, "inconsistent code"),
        (HandlesFaults, "crash", {"status": "forfeit"}, "forfeit in a game that handles faults"),
        (HandlesFaults, "limit_exceeded", {"code": "timeout"}, "inconsistent code"),
        (Turns, "forfeit", {"code": "ok"}, "without a valid failure code"),
        (Turns, "forfeit", {"code": None}, "without a valid failure code"),
        (Turns, "forfeit", {"code": "bad_value"}, "without a valid failure code"),
    ],
)
def test_status_code_and_consequence_agree(game, ending, change, message):
    scripts = {
        "ok": good,
        "timeout": slow({1: 101}),
        "error": says({1: [{"type": "error", "id": 1, "message": "failed"}]}),
        "invalid": says({1: [{"type": "action", "id": 1, "action": {"kind": "go", "n": -1}}]}),
        "protocol": says({1: [b"not JSON"]}),
        "crash": says({1: ["exited"]}),
        "limit_exceeded": says({1: ["limit_exceeded"]}),
        "forfeit": slow({1: 101}),
    }
    replay = play(game, scripts[ending], failures=1 if ending == "forfeit" else 3).replay
    deal, step, *rest = replay.steps
    [answer] = step.actions
    assert answer.status == ending
    forged = step.model_copy(update={"actions": (answer.model_copy(update=change),)})
    difference = check(replace(replay, steps=(deal, forged, *rest)), game) or ""
    assert difference.startswith("the answer in step 1 of player 0 to request 1")
    assert message in difference


@pytest.mark.parametrize("ending", ["completed", "void", "added"])
def test_result_faults_agree_with_recorded_forfeits(ending):
    if ending == "void":
        played = play(Fails, slow({3: 101}), good, failures=1)
        assert played.result.last_actions
        assert played.result.last_actions[0].status == "forfeit"
        game = Fails
    else:
        played = play(Turns, slow({1: 101}) if ending == "completed" else good, failures=1)
        game = Turns
    faults = (
        (Fault(seat=0, step=0, code="timeout"),)
        if ending == "added"
        else tuple(fault for fault in played.result.faults if fault.seat is None)
    )
    result = played.result.model_copy(update={"faults": faults})
    message = "unmatched" if ending == "added" else "lacks the timeout forfeit fault"
    assert message in (check(replace(played.replay, result=result), game) or "")


def test_a_completed_result_cannot_hold_last_actions(replay):
    result = replay.result.model_copy(update={"last_actions": ()})
    assert "last_actions" in (check(replace(replay, result=result)) or "")


def test_a_replay_with_an_unknown_result_status_cannot_be_rerun(replay):
    result = replay.result.model_copy(update={"status": "abandoned"})
    with pytest.raises(RerunError, match="unknown result status"):
        _ = check(replace(replay, result=result))


def test_an_answer_with_the_wrong_number_names_the_player_and_step(replay):
    deal, step, *rest = replay.steps
    [answer] = step.actions
    forged = step.model_copy(update={"actions": (answer.model_copy(update={"request_id": 50}),)})
    assert check(replace(replay, steps=(deal, forged, *rest))) == (
        "the answer in step 1 of player 0 to request 50 was not expected"
    )


def test_an_unrecorded_forfeit_can_follow_a_host_failure(monkeypatch):
    write = ReplayWriter.write

    def fail_after_first_request(self, step):
        if step.step == 1:
            raise ReplayError("the next step could not be written")
        write(self, step)

    monkeypatch.setattr(ReplayWriter, "write", fail_after_first_request)
    played = play(Turns, slow({1: 101}), failures=1)
    assert played.result.status == "void"
    assert played.result.last_actions is None
    assert [fault.code for fault in played.result.faults] == ["timeout", "host_fault"]
    result = played.result.model_copy(update={"faults": played.result.faults[:1]})
    assert "unmatched" in (check(replace(played.replay, result=result)) or "")


def read_records(records):
    data = b"".join(
        json.dumps(record, separators=(",", ":")).encode() + b"\n" for record in records
    )
    footer = {"type": "footer", "records": len(records), "sha256": hashlib.sha256(data).hexdigest()}
    replay = read_replay(io.BytesIO(data + json.dumps(footer).encode() + b"\n"))
    assert replay.verdict == "complete"
    return replay


@pytest.mark.parametrize(
    "field", ["debug", "observation", "reason", "future_field", "future_record"]
)
def test_padding_cannot_justify_a_full_replay_stop(replay, monkeypatch, field):
    # Leave enough room for a next step, with a margin smaller than the added padding.
    host = connect(Turns)
    limit = host.description.max_bytes + 210_000 + 30_000
    monkeypatch.setattr("ergodiac.engine.match.rerun.MAX_STEPS", limit)
    header = replay.header.model_dump(mode="json")
    deal, last = (step.model_dump(mode="json") for step in replay.steps[:2])
    records = [header, deal, last]
    padding = "🂡" * 10_000
    if field == "debug":
        last["debug"] = [padding]
    elif field == "observation":
        last["requests"][0]["observation"] = {"padding": padding}
    elif field == "reason":
        last["actions"][0]["reason"] = padding
    elif field == "future_field":
        last[field] = padding
    else:
        records.append({"type": "future_record", "padding": padding})
    result = replay.result.model_dump(mode="json")
    result["stopped"] = "replay_full"
    records.extend([result, replay.seeds.model_dump(mode="json")])
    assert "room for another step" in (play_again(read_records(records), host) or "")

    header["engine_version"] = "999.0"
    with pytest.raises(RerunError, match=r"999\.0.*cannot tell whether it was full"):
        _ = play_again(read_records(records), connect(Turns))


@pytest.mark.parametrize("change", [{"status": "future_status"}, {"code": "future_code"}])
def test_an_unknown_answer_value_makes_the_rerun_inconclusive(replay, change):
    deal, step, *rest = replay.steps
    [answer] = step.actions
    altered = step.model_copy(update={"actions": (answer.model_copy(update=change),)})
    name, value = next(iter(change.items()))
    message = f"the answer in step 1 of player 0 to request 1 has an unknown {name}: '{value}'"
    with pytest.raises(RerunError, match=message):
        _ = check(replace(replay, steps=(deal, altered, *rest)))


def test_an_unknown_result_fault_code_makes_the_rerun_inconclusive(replay):
    fault = Fault(code="future_code", seat=0, step=1)
    result = replay.result.model_copy(update={"faults": (fault,)})
    with pytest.raises(RerunError, match="step 1, player 0 has an unknown code: 'future_code'"):
        _ = check(replace(replay, result=result))
