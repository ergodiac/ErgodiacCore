"""The replays in other processes share the same time limit."""

import subprocess
from types import SimpleNamespace

import pytest
from take_stones import TakeStones

from ergodiac.core.boundary import GameError
from ergodiac.engine.check import process


@pytest.mark.parametrize(("seconds", "budget", "answered"), [(None, 60, False), (15, 90, True)])
def test_replays_share_a_deadline_and_read_an_answer_after_it(
    monkeypatch, seconds, budget, answered
):
    elapsed = 0.0
    waits = []

    class Replay:
        stdin = None

        def __init__(self, *, answered):
            self.answered = answered

        def wait(self, timeout=None):
            nonlocal elapsed
            if timeout is None:
                return 0
            waits.append(timeout)
            if self.answered:
                return 0
            elapsed += timeout
            raise subprocess.TimeoutExpired("replay", timeout)

        def communicate(self, timeout=None):
            self.wait(timeout)
            return (b'{"described":false}' if self.answered else b""), None

        def kill(self):
            pass

    replays = iter((Replay(answered=False), Replay(answered=False), Replay(answered=answered)))

    def start(*args, stdout, **kwargs):
        replay = next(replays)
        if replay.answered and stdout != subprocess.PIPE:
            stdout.write(b'{"described":false}')
        return replay

    monkeypatch.setattr(subprocess, "Popen", start)
    monkeypatch.setattr(process, "time", SimpleNamespace(monotonic=lambda: elapsed), raising=False)
    with process.Again(TakeStones) as again:
        monkeypatch.setattr(again, "_played", (object(),))
        if answered:
            with pytest.raises(GameError, match="describes itself differently"):
                again.difference(seconds=seconds)
        else:
            assert again.difference(seconds=seconds) is None
            assert again.missing == "the new process stopped, or took too long"
    assert waits == [budget, 0, 0]
    assert elapsed == budget
