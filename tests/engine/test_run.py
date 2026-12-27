"""The call for organisers, with real bots on every example."""

import asyncio
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest
from kuhn_poker import KuhnPoker
from power_market import PowerMarket
from sealed_bid import SealedBid
from take_stones import TakeStones

from ergodiac.core.bots import BotFilesError, bot_files, bot_hash
from ergodiac.core.clock import Clock
from ergodiac.core.local import connect
from ergodiac.core.replay_file import read_replay
from ergodiac.core.seeds import MasterSeed
from ergodiac.engine import BotEntry, MatchRequest, run_match
from ergodiac.engine.match import play_again
from ergodiac.engine.run import best_launcher
from ergodiac.engine.supervisor import Fence, PlainLauncher

HERE = Path(__file__).parent
CLOCK = Clock(handshake_ms=20_000, per_move_ms=20_000, bank_ms=0)


@pytest.fixture
def folder(tmp_path):
    """The folder of a bot that plays every example."""
    place = tmp_path / "bot"
    place.mkdir()
    shutil.copy(HERE / "odd_bot.py", place / "bot.py")
    return place


def request(folder, count, **changes):
    bot = BotEntry(name="first", folder=folder, command=("python", "bot.py", "proper"))
    fields: dict[str, Any] = {"clock": CLOCK} | changes
    return MatchRequest(bots=(bot,) * count, **fields)


def read(path):
    with path.open("rb") as file:
        return read_replay(file)


def test_the_code_in_the_guide_works(folder, tmp_path, monkeypatch, capsys):
    guide = (HERE.parents[1] / "docs" / "running-a-match.md").read_text(encoding="utf-8")
    first, _, again = re.findall(r"```python\n(.*?)```", guide, re.DOTALL)
    source = (folder / "bot.py").read_text().replace("mode = sys.argv[1]", 'mode = "proper"')
    for name in ("ada", "grace"):
        place = tmp_path / "bots" / name
        place.mkdir(parents=True)
        (place / "bot.py").write_text(source)
    monkeypatch.chdir(tmp_path)
    exec(first + again, {})  # noqa: S102  # reason: the guide's own code
    assert capsys.readouterr().out.endswith("Every step is the same.\n")


@pytest.mark.parametrize(
    ("game", "players"), [(TakeStones, 2), (KuhnPoker, 2), (SealedBid, 2), (PowerMarket, 1)]
)
def test_real_bots_play_every_example(folder, tmp_path, game, players):
    path = tmp_path / "match.jsonl"
    report = run_match(request(folder, players), connect(game), path)
    assert (report.result.status, report.result.notes) == ("completed", ())
    replay = read(path)
    assert replay.result == report.result
    assert play_again(replay, connect(game)) is None
    assert replay.header is not None
    [version] = {bot.version_hash for bot in replay.header.players}
    assert version == bot_hash(("python", "bot.py", "proper"), bot_files(folder))
    assert replay.header.supervisor is not None
    assert replay.header.supervisor["launcher"] == best_launcher().name


def test_the_same_seed_gives_the_same_match(folder, tmp_path):
    def steps(name):
        run_match(
            request(folder, 2), connect(KuhnPoker), tmp_path / name, seed=MasterSeed("5a" * 32)
        )
        return [(step.state, step.events, step.draws) for step in read(tmp_path / name).steps]

    assert steps("one") == steps("two")


def test_it_works_inside_an_event_loop(folder, tmp_path):
    async def play():
        await asyncio.sleep(0)
        return run_match(request(folder, 2), connect(TakeStones), tmp_path / "m")

    assert asyncio.run(play()).result.status == "completed"


def test_an_author_gets_what_the_bot_was_sent(folder, tmp_path):
    kept = tmp_path / "kept"
    kept.mkdir()
    run_match(request(folder, 2), connect(TakeStones), tmp_path / "m", author_files=kept)
    lines = [json.loads(line) for line in (kept / "bot1.jsonl").read_bytes().splitlines()]
    assert (lines[0]["type"], lines[0]["seat"], lines[-1]["type"]) == ("hello", 1, "end")
    assert (kept / "bot0.log").read_bytes() == b""


def test_an_old_replay_is_never_replaced(folder, tmp_path):
    path = tmp_path / "match.jsonl"
    path.write_text("old")
    with pytest.raises(FileExistsError):
        run_match(request(folder, 2), connect(TakeStones), path)
    assert path.read_text() == "old"


def test_the_files_of_an_earlier_match_are_never_replaced(folder, tmp_path):
    kept = tmp_path / "kept"
    with pytest.raises(FileNotFoundError):
        run_match(request(folder, 2), connect(TakeStones), tmp_path / "m", author_files=kept)
    kept.mkdir()
    (kept / "bot1.log").write_text("old")
    with pytest.raises(FileExistsError, match=r"bot1\.log"):
        run_match(request(folder, 2), connect(TakeStones), tmp_path / "m", author_files=kept)
    assert [file.name for file in kept.iterdir()] == ["bot1.log"]
    assert not (tmp_path / "m").exists()


def test_a_wrong_request_leaves_nothing(folder, tmp_path):
    with pytest.raises(ValueError, match="for 2 to 2 players"):
        run_match(request(folder, 1), connect(TakeStones), tmp_path / "m")
    (folder / "link").symlink_to(HERE) if sys.platform != "win32" else (folder / "x\ud800").touch()
    with pytest.raises(BotFilesError):
        run_match(request(folder, 2), connect(TakeStones), tmp_path / "m")
    assert not (tmp_path / "m").exists()


def test_a_ranked_match_needs_the_fence(folder, tmp_path):
    with pytest.raises(ValueError, match=r"needs more protection. Missing: children_end"):
        run_match(
            request(folder, 2, ranked=True),
            connect(TakeStones),
            tmp_path / "m",
            launcher=PlainLauncher(),
        )
    assert not (tmp_path / "m").exists()


@pytest.mark.skipif(not isinstance(best_launcher(), Fence), reason="there is no fence here")
def test_a_ranked_match(folder, tmp_path):
    # The bot looks for a file that does not count towards its version.
    (folder / "matches").mkdir()
    (folder / "matches" / "notes").write_text("x")
    source = (folder / "bot.py").read_text()
    check = "import os, sys\nif os.path.exists('matches'): sys.exit('it is here')\n"
    (folder / "bot.py").write_text(check + source)
    game = connect(TakeStones)
    assert run_match(request(folder, 2), game, tmp_path / "a").result.status == "void"
    path = tmp_path / "b"
    report = run_match(request(folder, 2, ranked=True), connect(TakeStones), path)
    assert report.result.status == "completed"
    header = read(path).header
    assert header is not None
    assert (header.ranked, header.pinned) == (True, True)


@pytest.mark.skipif(not isinstance(best_launcher(), Fence), reason="there is no fence here")
def test_a_ranked_match_needs_limits_and_cores(folder, tmp_path):
    with pytest.raises(ValueError, match=r"Missing: memory$"):
        run_match(
            request(folder, 2, ranked=True, memory_mb=None), connect(TakeStones), tmp_path / "m"
        )
    with pytest.raises(ValueError, match=r"Missing: own_core$"):
        run_match(
            request(folder, 2, ranked=True),
            connect(TakeStones),
            tmp_path / "m",
            launcher=Fence(cores=[0]),
        )
