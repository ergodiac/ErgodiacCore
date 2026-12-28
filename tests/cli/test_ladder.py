"""The command `ergodiac ladder`."""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from ergodiac.cli import ladder, ladder_game, main
from ergodiac.cli.ladder_folder import LadderFolder
from ergodiac.core.replay import Fault, Result
from ergodiac.engine.ladder import LadderStore

GUIDE = Path(__file__).parents[2] / "docs" / "running-a-ladder.md"
TAKES = 'return {"type": "take", "count": 1}'
CLOCK = "[clock]\nhandshake_ms = 60000\nper_move_ms = 60000\nbank_ms = 0"


@pytest.fixture(autouse=True)
def place(folder, bot):
    """A ladder with three bots, of which each takes one stone at a time."""
    text = f'game = "take_stones"\nplayers = 2\n{CLOCK}\n[config]\nstones = 3\n'
    (folder / "ladder.toml").write_text(text, encoding="utf-8")
    (folder / "bots").mkdir()
    for name in ("a", "b", "c"):
        (folder / bot(name, TAKES)).rename(folder / "bots" / name)
    return folder


def breaks(place, name):
    (place / "bots" / name / "bot.py").write_text("raise SystemExit(3)")


def shown(capsys):
    capsys.readouterr()
    assert main(["ladder", ".", "--show", "--json"]) == 0
    return {line["bot"]: line for line in json.loads(capsys.readouterr().out)["lines"]}


def test_a_ladder_plays_ranks_and_goes_on(place, capsys):
    assert main(["ladder", ".", "--rounds", "2"]) == 0
    out, err = capsys.readouterr()
    assert out.startswith("a: new\nb: new\nc: new\nround 1, table 1, game 1: ")
    assert "round 2, table 2, game 2: " in out
    assert "round 3" not in out
    assert "can read your files" in err
    assert len(list((place / "games").iterdir())) == 4

    assert main(["ladder", ".", "--rounds", "1"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("round 3, table 3, game 1: ")
    assert "round 4" not in out
    lines = shown(capsys)
    assert {name: line["games"] for name, line in lines.items()} == {"a": 4, "b": 4, "c": 4}
    assert sum(line["points"] for line in lines.values()) == pytest.approx(1.5)


def test_an_interrupted_round_counts_as_the_first(monkeypatch, capsys):
    play = ladder_game.play_apart
    count = 0

    def interrupted(*task):
        nonlocal count
        count += 1
        if count == 2:
            raise KeyboardInterrupt
        return play(*task)

    monkeypatch.setattr(ladder, "play_apart", interrupted)
    assert main(["ladder", "."]) == 130
    assert "place  bot" in capsys.readouterr().out
    assert main(["ladder", ".", "--rounds", "1"]) == 0
    out = capsys.readouterr().out
    assert re.findall(r"round .*?(?=:)", out) == ["round 1, table 1, game 2"]


def test_a_bot_that_does_not_start_is_paused_and_can_resume(place, capsys):
    text = (place / "ladder.toml").read_text()
    (place / "ladder.toml").write_text(f"{text}[rules]\nfailed_in_a_row = 1\n")
    breaks(place, "c")
    assert main(["ladder", ".", "--rounds", "3"]) == 0
    out = capsys.readouterr().out
    assert "no result. Did not start: c\nc is paused, as it often does not start\n" in out
    assert shown(capsys)["c"]["paused"] is True
    assert main(["ladder", ".", "--resume", "c"]) == 0
    assert capsys.readouterr().out == "c plays again\n"
    assert shown(capsys)["c"]["paused"] is False
    assert main(["ladder", ".", "--resume", "d"]) == 2
    assert "there is no bot 'd' in this ladder" in capsys.readouterr().err


def test_a_computer_that_fails_again_and_again_stops_the_ladder(monkeypatch, capsys):
    broken = Result(
        status="void", outcome=None, faults=(Fault(seat=None, code="host_fault"),), notes=("fire",)
    )
    monkeypatch.setattr(ladder, "play_apart", lambda *_: (None, broken))
    assert main(["ladder", "."]) == 2
    out, err = capsys.readouterr()
    assert out.count("no result. fire") == 3
    assert "the computer failed 3 times in a row: fire" in err


def test_too_few_bots_are_a_problem(place, capsys):
    text = (place / "ladder.toml").read_text()
    (place / "ladder.toml").write_text(f'{text}[authors]\na = "x"\nb = "x"\nc = "x"\n')
    assert main(["ladder", "."]) == 2
    assert "a table needs 2 bots of different authors" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("players = 2", "players = 3", "take_stones is for 2 to 2 players, not 3"),
        ("stones = 3", "stones = 0", "the game take_stones does not work"),
        ("take_stones", "chess", "there is no game called 'chess'"),
    ],
)
def test_settings_that_do_not_fit_the_game_are_a_problem(place, capsys, old, new, message):
    text = (place / "ladder.toml").read_text()
    (place / "ladder.toml").write_text(text.replace(old, new))
    assert main(["ladder", "."]) == 2
    assert message in capsys.readouterr().err


def test_a_damaged_file_is_a_problem(place, capsys):
    (place / "ladder.sqlite").write_bytes(b"what is this?" * 100)
    assert main(["ladder", ".", "--show"]) == 2
    assert "is not the file of a ladder, or is damaged" in capsys.readouterr().err


def test_a_ladder_without_games_has_an_empty_leaderboard(capsys):
    assert main(["ladder", ".", "--show"]) == 0
    assert capsys.readouterr().out == "There are no results yet\n"


@pytest.mark.skipif(sys.platform == "win32", reason="Windows ends the bots by itself")
@pytest.mark.parametrize(("name", "status"), [("SIGINT", 130), ("SIGTERM", 143)])
def test_a_signal_leaves_no_bot_behind(place, name, status):
    waits = "import os, pathlib, time\npathlib.Path(__file__).with_name(f'{}.pid').touch()\n"
    for bot in ("a", "b", "c"):
        text = waits.replace("{}", "{os.getpid()}") + "time.sleep(60)\n"
        (place / "bots" / bot / "bot.py").write_text(text)
    command = [sys.executable, "-m", "ergodiac.cli", "ladder", "."]
    # A shell script starts its background jobs with Ctrl+C switched off, perhaps also pytest.
    before = signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    finally:
        signal.signal(signal.SIGINT, before)
    with process:
        end = time.monotonic() + 30
        while len(files := list(place.glob("bots/*/*.pid"))) < 2 and time.monotonic() < end:
            time.sleep(0.02)
        process.send_signal(getattr(signal, name))
        _, errors = process.communicate(timeout=30)
    assert process.returncode == status
    assert b"Traceback" not in errors
    assert len(files) == 2
    for file in files:
        with pytest.raises(ProcessLookupError):
            os.kill(int(file.stem), 0)


def test_the_settings_in_the_guide_are_right(folder):
    examples = re.findall(r"```toml\n(.*?)```", GUIDE.read_text(encoding="utf-8"), re.DOTALL)
    assert len(examples) == 2
    for text in examples:
        (folder / "ladder.toml").write_text(text, encoding="utf-8")
        assert LadderFolder(folder).settings.players == 4
    # Apart from the fence and the authors, the long example shows the usual values.
    usual = {"game": "kaboom", "players": 4, "config": {"turn_cap": 150}, "ranked": True}
    changed = LadderFolder(folder).settings.model_dump(exclude={"authors"}, exclude_defaults=True)
    assert changed == usual


def test_a_game_keeps_its_settings_and_limits_without_its_replay(place):
    assert main(["ladder", ".", "--rounds", "1"]) == 0
    shutil.rmtree(place / "games")
    with LadderStore(place / "ladder.sqlite", "take_stones", 2) as store:
        header = store.games()[0].header
    assert header is not None
    # With the settings that nobody wrote down, as their usual values may change.
    assert header.config == {"stones": 3, "most": 3}
    assert header.clock.per_move_ms == 60000
    assert not header.ranked


def test_a_game_without_a_replay_has_no_header(place, monkeypatch):
    void = Result(status="void", outcome=None, faults=(Fault(seat=None, code="host_fault"),))
    monkeypatch.setattr(ladder, "play_apart", lambda *_: (None, void))
    assert main(["ladder", ".", "--rounds", "1"]) == 2
    with LadderStore(place / "ladder.sqlite", "take_stones", 2) as store:
        assert [game.header for game in store.games()] == [None] * 3
