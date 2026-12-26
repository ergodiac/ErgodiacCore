"""A folder for the commands to work in, and bots to play with."""

from functools import partial

import pytest

from ergodiac.cli import play
from ergodiac.core.clock import Clock
from ergodiac.engine import MatchRequest

BOT = """from ergodiac.sdk import Bot, run


class MyBot(Bot):
    def act(self, request):
        {}


if __name__ == "__main__":
    run(MyBot)
"""


@pytest.fixture
def folder(tmp_path, monkeypatch):
    """Work in an empty folder."""
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture
def bot(folder):
    """Return a function that makes a bot from the lines of its `act`."""

    def make(name, *lines):
        (folder / name).mkdir()
        body = "\n        ".join(lines)
        (folder / name / "bot.py").write_text(BOT.format(body), encoding="utf-8")
        return name

    return make


@pytest.fixture
def allowance(monkeypatch):
    """Return a function that sets the time for a move. The usual one is short on a busy machine."""

    def change(milliseconds):
        clock = Clock(handshake_ms=60_000, per_move_ms=milliseconds, bank_ms=0)
        monkeypatch.setattr(play, "MatchRequest", partial(MatchRequest, clock=clock))

    change(60_000)
    return change
