"""A bot can leave while the ladder reads its folder."""

import io
import shutil
import sys
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from ergodiac.cli import ladder, ladder_folder, ladder_game, main
from ergodiac.cli.ladder_folder import LadderFolder
from ergodiac.core.bots import bot_hash
from ergodiac.engine import run
from ergodiac.engine.ladder import LadderStore
from ergodiac.engine.supervisor import make_supervisor


@pytest.fixture
def place(tmp_path):
    (tmp_path / "ladder.toml").write_text('game = "take_stones"\nplayers = 2\n')
    for name in ("a", "b", "c"):
        bot = tmp_path / "bots" / name
        bot.mkdir(parents=True)
        (bot / "bot.py").write_text(
            "from ergodiac.sdk import Bot, run\n"
            "class Takes(Bot):\n"
            "    def act(self, request): return request.random_action()\n"
            "run(Takes)\n"
        )
    return tmp_path


@pytest.mark.parametrize("operation", ["is_file", "check_files", "bot_files", "bot_hash"])
def test_a_bot_can_leave_during_refresh(place, monkeypatch, operation):
    folder = LadderFolder(place)
    gone = folder.bots / "a"
    with LadderStore(folder.database, "take_stones", 2) as store:
        folder.refresh(store)
        read = getattr(ladder_folder, operation)

        def removed(*args):
            if gone.exists():
                shutil.rmtree(gone)
            return read(*args)

        monkeypatch.setattr(ladder_folder, operation, removed)
        assert folder.refresh(store) == ["a: gone"]
        assert {entry.name for entry in store.entries() if entry.gone} == {"a"}


def test_a_bot_can_leave_after_the_game_is_planned(place, monkeypatch, capsys):
    play = ladder_game.play_apart
    played = []

    def remove_then_play(task, seconds):
        if not played:
            shutil.rmtree(task.request.bots[0].folder)
        played.append(tuple(bot.name for bot in task.request.bots))
        return play(task, seconds)

    monkeypatch.setattr(ladder, "play_apart", remove_then_play)
    assert main(["ladder", str(place), "--rounds", "2"]) == 0
    gone = played[0][0]
    assert all(gone not in seats for seats in played[1:])
    assert len(played) == 3
    assert f"{gone}: gone" in capsys.readouterr().out


@pytest.mark.parametrize("operation", ["bot_files", "bot_hash", "copy"])
def test_a_bot_can_leave_while_a_game_reads_it(place, monkeypatch, operation):
    gone = place / "bots" / "a"
    out = place / "game"
    out.mkdir()
    folder = LadderFolder(place)
    task = ladder_game.Task(
        game="take_stones",
        request=run.MatchRequest(
            bots=(folder.bot("a"), folder.bot("b")), ranked=operation == "copy"
        ),
        folder=out,
    )
    monkeypatch.setattr(
        sys,
        "stdin",
        SimpleNamespace(buffer=io.BytesIO(task.model_dump_json().encode())),
    )
    module = shutil if operation == "copy" else run
    read = getattr(module, operation)

    def removed(*args):
        shutil.rmtree(gone)
        return read(*args)

    monkeypatch.setattr(module, operation, removed)
    assert ladder_game.main() == 4


def test_a_bot_that_cannot_be_read_is_still_an_error(place, monkeypatch):
    def denied(_folder):
        raise PermissionError("access denied")

    monkeypatch.setattr(ladder_folder, "bot_files", denied)
    assert main(["ladder", str(place), "--rounds", "2"]) == 2


def test_a_missing_file_in_a_bot_that_is_still_there_is_an_error(place, monkeypatch, capsys):
    def lost_file(command, files):
        files["bot.py"].unlink()
        return bot_hash(command, files)

    monkeypatch.setattr(ladder_folder, "bot_hash", lost_file)
    assert main(["ladder", str(place), "--rounds", "2"]) == 2
    assert "bot.py" in capsys.readouterr().err


def test_a_bot_can_leave_between_hashing_and_launch(place, monkeypatch):
    folder = LadderFolder(place)
    out = place / "game"
    out.mkdir()
    task = ladder_game.Task(
        game="take_stones",
        request=run.MatchRequest(bots=(folder.bot("a"), folder.bot("b"))),
        folder=out,
    )

    def remove_then_make(*args, **kwargs):
        shutil.rmtree(folder.bot("a").folder)
        return make_supervisor(*args, **kwargs)

    def child(*_args, **_kwargs):
        def communicate(text, **_options):
            monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(text)))
            process.returncode = ladder_game.main()
            return b"", b""

        process = SimpleNamespace(communicate=communicate, returncode=None)
        return nullcontext(process)

    monkeypatch.setattr(run, "make_supervisor", remove_then_make)
    monkeypatch.setattr(
        ladder_game, "subprocess", SimpleNamespace(Popen=child, PIPE=-1, DEVNULL=-3)
    )
    with pytest.raises(getattr(ladder_game, "BotGoneError", ValueError)):
        ladder_game.play_apart(task, 120)


def test_a_game_with_the_same_exit_status_is_still_a_host_fault(place, monkeypatch):
    out = place / "game"
    out.mkdir()
    task = ladder_game.Task(
        game="take_stones",
        request=run.MatchRequest(bots=(LadderFolder(place).bot("a"),)),
        folder=out,
    )
    process = SimpleNamespace(returncode=4, communicate=lambda *_args, **_kwargs: (b"", b""))
    monkeypatch.setattr(
        ladder_game,
        "subprocess",
        SimpleNamespace(Popen=lambda *_a, **_k: nullcontext(process), PIPE=-1, DEVNULL=-3),
    )
    _, result = ladder_game.play_apart(task, 120)
    assert result.faults[0].code == "host_fault"
