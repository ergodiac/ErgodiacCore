"""A game can keep asking for a failed seat, but sends nothing to its process."""

import io
import json

from test_match import SEED, Kept, Turns
from test_supervisor import LAUNCHER, SOON, odd

from ergodiac.core.clock import Clock
from ergodiac.core.local import connect
from ergodiac.core.replay_file import read_replay
from ergodiac.engine.match import BotVersion, MatchSettings, play_match
from ergodiac.engine.supervisor import make_supervisor


class KeepsAsking(Turns):
    properties = Turns.properties.model_copy(update={"handles_faults": True})


def test_no_message_is_sent_after_a_crash(monkeypatch):
    supervisor = make_supervisor([odd("crash"), odd("good")], LAUNCHER)
    start = supervisor.start
    sent = [[], []]

    def record(send, messages):
        def send_and_record(data, *, asks=False):
            messages.extend(json.loads(line) for line in data.splitlines())
            send(data, asks=asks)

        return send_and_record

    def start_recording():
        bots = start()
        for bot, messages in zip(bots, sent, strict=True):
            monkeypatch.setattr(bot, "send", record(bot.send, messages))
        return bots

    monkeypatch.setattr(supervisor, "start", start_recording)
    settings = MatchSettings(
        match_id="m",
        game_version="1",
        bots=tuple(BotVersion(name=f"bot{seat}", version_hash="0" * 64) for seat in range(2)),
        clock=Clock(handshake_ms=SOON, per_move_ms=SOON, bank_ms=0),
        observation="recent",
    )
    file = Kept()
    report = play_match(settings, connect(KeepsAsking), supervisor, file, seed=SEED)

    assert report.result.status == "completed"
    replay = read_replay(io.BytesIO(file.data))
    first, crashed, *later = [
        action for step in replay.steps for action in step.actions if action.seat == 0
    ]
    assert (first.status, crashed.status) == ("ok", "crash")
    assert crashed.reason == "it ended with code 1"
    assert len(later) == 10
    assert [message["id"] for message in sent[1] if message["type"] == "act"] == list(range(1, 13))
    assert [message["type"] for message in sent[0]] == ["hello", "act", "event", "act"]
