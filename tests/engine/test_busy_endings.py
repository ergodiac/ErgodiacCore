"""A request keeps its busy flag if it ends the bot."""

import pytest
from scripted import ScriptedBot, good
from test_match import Turns, play

from ergodiac.engine.supervisor import Fact
from ergodiac.games.kaboom.game import Kaboom


@pytest.mark.parametrize("ending", ["exited", {"type": "error", "message": "stopped"}])
def test_a_busy_crash_does_not_cost_a_kaboom_penalty(ending):
    def bot(message):
        if message["type"] == "act" and message["id"] == 1:
            assert message["phase"] == "first_look"
            # The first look times out. The bot crashes during its next request, a turn.
            yield 150, ending
        elif message["type"] == "hello":
            yield from good(message)

    played = play(Kaboom, good, bot, about={"max_steps": 2})
    first, turn = played.replay.steps[1:]
    assert first.actions[1].status == "timeout"
    assert not any(event.kind == "penalty" for event in turn.events)
    assert [(answer.status, answer.busy) for answer in turn.actions] == [("crash", True)]


def test_a_busy_bot_stopped_for_unread_input_keeps_its_busy_flag(monkeypatch):
    def bot(message):
        if message["type"] != "act" or message["id"] != 1:
            yield from good(message)

    def judge(self, at):
        return Fact("limit_exceeded", at, detail="unread")

    monkeypatch.setattr(ScriptedBot, "judge_unread", judge)
    played = play(Turns, bot, about={"handles_faults": True, "max_steps": 3})

    answers = [answer for step in played.replay.steps for answer in step.actions]
    assert [(answer.status, answer.busy) for answer in answers] == [
        ("timeout", None),
        ("limit_exceeded", True),
        ("crash", None),
    ]


@pytest.mark.parametrize("ending", ["exited", {"type": "error", "message": "stopped"}])
def test_a_late_answer_before_the_crash_does_not_make_the_bot_free(ending):
    def bot(message):
        if message["type"] == "act" and message["id"] == 1:
            # This comes during request 2, when the bot already owed it.
            yield 150, {"type": "action", "id": 1, "action": {"kind": "go", "n": 0}}
            yield 1, ending
        else:
            yield from good(message)

    played = play(Turns, bot, about={"handles_faults": True, "max_steps": 3})
    answers = [answer for step in played.replay.steps for answer in step.actions]
    assert [(answer.status, answer.busy) for answer in answers[:2]] == [
        ("timeout", None),
        ("crash", True),
    ]
