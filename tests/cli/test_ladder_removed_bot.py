"""A bot can leave while the ladder reads its folder."""

import io
import os
import shutil
import subprocess
import sys
import time
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from ergodiac.cli import ladder, ladder_folder, ladder_game, main
from ergodiac.cli.files import is_file
from ergodiac.cli.ladder_bot import read_bot
from ergodiac.cli.ladder_folder import LadderFolder
from ergodiac.cli.ladder_game import BotGoneError
from ergodiac.cli.problem import Problem
from ergodiac.core.bots import BotFilesError, bot_files, bot_hash
from ergodiac.engine import run
from ergodiac.engine._bot_reads import bot_reader
from ergodiac.engine.ladder import LadderStore
from ergodiac.engine.match import play_match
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
    with LadderStore(place / "ladder.sqlite", "take_stones", 2) as store:
        assert len(list((place / "games").iterdir())) == len(store.games()) == 2


def _task(place, *, ranked=False):
    out = place / "game"
    out.mkdir()
    folder = LadderFolder(place)
    return ladder_game.Task(
        game="take_stones",
        request=run.MatchRequest(bots=(folder.bot("a"), folder.bot("b")), ranked=ranked),
        folder=out,
    )


def _use_game_process_in_place(monkeypatch):
    def child(*_args, **_kwargs):
        def communicate(text, **_options):
            monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(text)))
            process.returncode = ladder_game.main()
            return b"", b""

        process = SimpleNamespace(communicate=communicate, returncode=None)
        return nullcontext(process)

    monkeypatch.setattr(
        ladder_game, "subprocess", SimpleNamespace(Popen=child, PIPE=-1, DEVNULL=-3)
    )


@pytest.mark.parametrize("operation", ["bot_files", "bot_hash", "copy"])
def test_a_bot_can_leave_while_a_game_reads_it(place, monkeypatch, operation):
    gone = place / "bots" / "a"
    task = _task(place, ranked=operation == "copy")
    _use_game_process_in_place(monkeypatch)
    module = shutil if operation == "copy" else run
    read = getattr(module, operation)

    def removed(*args):
        shutil.rmtree(gone)
        return read(*args)

    monkeypatch.setattr(module, operation, removed)
    with pytest.raises(BotGoneError):
        ladder_game.play_apart(task, 120)
    assert not task.folder.exists()


def test_a_ranked_copy_can_lose_a_file_before_it_is_read(place, monkeypatch):
    task = _task(place, ranked=True)
    _use_game_process_in_place(monkeypatch)
    lost = place / "bots" / "a" / "extra.txt"
    lost.touch()
    copy = shutil.copy

    def changed(source, target):
        if Path(source) == lost:
            lost.unlink()
            try:
                return copy(source, target)
            finally:
                lost.touch()  # The parent sees a complete folder again.
        return copy(source, target)

    monkeypatch.setattr(shutil, "copy", changed)
    with pytest.raises(BotGoneError):
        ladder_game.play_apart(task, 120)
    assert not task.folder.exists()


def test_a_bot_that_cannot_be_read_is_still_an_error(place, monkeypatch):
    def denied(_folder):
        raise PermissionError("access denied")

    monkeypatch.setattr(ladder_folder, "bot_files", denied)
    assert main(["ladder", str(place), "--rounds", "2"]) == 2


def test_a_folder_that_stays_without_bot_py_is_still_an_error(place, monkeypatch, capsys):
    (place / "bots" / "a" / "bot.py").unlink()
    seconds = iter(range(100))
    monkeypatch.setattr(time, "monotonic", lambda: next(seconds))
    assert main(["ladder", str(place), "--rounds", "2"]) == 2
    assert "has no bot.py" in capsys.readouterr().err


def test_a_bot_can_be_replaced_between_reads(place, monkeypatch):
    folder = LadderFolder(place)
    bot = folder.bots / "a"
    extra = bot / "old.txt"
    extra.touch()
    with LadderStore(folder.database, "take_stones", 2) as store:
        folder.refresh(store)

        def replaced(command, files):
            if extra.exists():
                saved = place / "old-a"
                bot.rename(saved)
                bot.mkdir()
                shutil.copyfile(saved / "bot.py", bot / "bot.py")
            return bot_hash(command, files)

        monkeypatch.setattr(ladder_folder, "bot_hash", replaced)
        assert folder.refresh(store) == ["a: a new version"]


def test_a_replacement_can_arrive_after_the_bot_py_check(place, monkeypatch):
    folder = LadderFolder(place)
    bot = folder.bots / "a"
    entry = bot / "bot.py"
    source = entry.read_text()
    with LadderStore(folder.database, "take_stones", 2) as store:
        folder.refresh(store)

        def replaced(path):
            if path == entry:
                monkeypatch.setattr(ladder_folder, "is_file", is_file)
                bot.rename(place / "old-a")
                bot.mkdir()
                try:
                    return is_file(path)
                finally:
                    entry.write_text(source + "# new\n")
            return is_file(path)

        monkeypatch.setattr(ladder_folder, "is_file", replaced)
        assert folder.refresh(store) == ["a: a new version"]


@pytest.mark.skipif(shutil.which("rm") is None, reason="this trial uses rm -rf")
def test_rm_rf_can_remove_many_listed_files_before_the_bot_folder(place, monkeypatch):
    rm = shutil.which("rm")
    assert rm is not None
    folder = LadderFolder(place)
    data = folder.bots / "a" / "data"
    data.mkdir()
    for number in range(300):
        (data / str(number)).touch()
    with LadderStore(folder.database, "take_stones", 2) as store:
        folder.refresh(store)

        def removed(command, files):
            if data.exists():
                # Remove the contents first, as rm -rf does before removing a bot folder.
                subprocess.run([rm, "-rf", str(data)], check=True)
            return bot_hash(command, files)

        monkeypatch.setattr(ladder_folder, "bot_hash", removed)
        assert folder.refresh(store) == ["a: a new version"]


def test_a_bot_can_leave_between_hashing_and_launch(place, monkeypatch):
    task = _task(place)
    _use_game_process_in_place(monkeypatch)

    def remove_then_make(*args, **kwargs):
        shutil.rmtree(task.request.bots[0].folder)
        return make_supervisor(*args, **kwargs)

    monkeypatch.setattr(run, "make_supervisor", remove_then_make)
    with pytest.raises(BotGoneError):
        ladder_game.play_apart(task, 120)
    assert not task.folder.exists()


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


def test_a_repeatedly_changing_bot_sits_out_until_another_game_can_play(place, monkeypatch):
    played = []
    failures = []
    play = ladder_game.play_apart

    def changing(task, seconds):
        names = {bot.name for bot in task.request.bots}
        if not played and (not failures or failures[0] in names):
            fails = failures[0] if failures else task.request.bots[0].name
            failures.append(fails)
            shutil.rmtree(task.folder)
            raise BotGoneError({fails})
        played.append(names)
        return play(task, seconds)

    monkeypatch.setattr(ladder, "play_apart", changing)
    assert main(["ladder", str(place), "--rounds", "2"]) == 0
    assert len(failures) == 2
    assert failures[0] not in played[0]
    with LadderStore(place / "ladder.sqlite", "take_stones", 2) as store:
        games = store.games()
        assert len({(game.block, game.game) for game in games}) == len(games)
        assert len(list((place / "games").iterdir())) == len(games)


def _after_game(monkeypatch, change):
    play = ladder_game.play_apart
    games = []

    def finish(task, seconds):
        replay, result = play(task, seconds)
        games.append(result)
        change(len(games))
        return replay, result

    monkeypatch.setattr(ladder, "play_apart", finish)
    return games


def test_slow_removal_does_not_stop_a_running_ladder(place, monkeypatch, capsys):
    bot = place / "bots" / "a"
    removed = []

    def change(game):
        if game == 1:
            (bot / "bot.py").unlink()
        elif game == 3:
            shutil.rmtree(bot)
            removed.append(bot)

    _after_game(monkeypatch, change)
    assert main(["ladder", str(place), "--rounds", "3"]) == 0
    assert removed == [bot]
    assert capsys.readouterr().out.count("has no bot.py") == 1


def test_a_new_bot_can_get_bot_py_last(place, monkeypatch, capsys):
    bot = place / "bots" / "d"

    def change(game):
        if game == 1:
            bot.mkdir()
        elif game == 3:
            shutil.copyfile(place / "bots" / "b" / "bot.py", bot / "bot.py")

    _after_game(monkeypatch, change)
    assert main(["ladder", str(place), "--rounds", "3"]) == 0
    out = capsys.readouterr().out
    assert out.count("has no bot.py") == 1
    assert "d: new" in out


def _take_every_bot_away(place, monkeypatch):
    hold = place / "hold"
    hold.mkdir()

    def change(game):
        if game == 1:
            for bot in (place / "bots").iterdir():
                bot.rename(hold / bot.name)

    games = _after_game(monkeypatch, change)
    return hold, games


def test_waits_for_all_bots_to_return(place, monkeypatch, capsys):
    hold, games = _take_every_bot_away(place, monkeypatch)
    sleeps = []

    def returned(seconds):
        sleeps.append(seconds)
        for bot in hold.iterdir():
            bot.rename(place / "bots" / bot.name)

    monkeypatch.setattr(ladder, "time", SimpleNamespace(monotonic=lambda: 0, sleep=returned))
    assert main(["ladder", str(place), "--rounds", "2"]) == 0
    assert sleeps == [1]
    assert len(games) == 4
    assert all(game.status == "completed" for game in games)
    assert capsys.readouterr().out.count("Waiting for") == 1


def test_wait_ends_when_the_bots_stay_away(place, monkeypatch, capsys):
    _take_every_bot_away(place, monkeypatch)
    sleeps = []
    monkeypatch.setattr(ladder, "_BOT_WAIT_SECONDS", 2, raising=False)
    monkeypatch.setattr(
        ladder, "time", SimpleNamespace(monotonic=lambda: sum(sleeps), sleep=sleeps.append)
    )
    assert main(["ladder", str(place), "--rounds", "2"]) == 2
    out, err = capsys.readouterr()
    assert sleeps == [1, 1]
    assert out.count("Waiting for") == 1
    assert "a table needs 2 bots" in err


def test_a_pause_does_not_start_a_wait(place, monkeypatch, capsys):
    shutil.rmtree(place / "bots" / "c")
    (place / "bots" / "a" / "bot.py").write_text("raise SystemExit(1)\n")
    with (place / "ladder.toml").open("a") as config:
        config.write("[rules]\nfailed_in_a_row = 1\n")
    monkeypatch.setattr(ladder, "time", SimpleNamespace(sleep=lambda _: pytest.fail("waited")))
    assert main(["ladder", str(place), "--rounds", "2"]) == 2
    out, err = capsys.readouterr()
    assert "a is paused" in out
    assert "Waiting for" not in out
    assert "a table needs 2 bots" in err


@pytest.mark.parametrize("failure", [BotFilesError, PermissionError])
def test_an_unusable_bot_can_return_while_other_bots_play(place, monkeypatch, capsys, failure):
    bot = place / "bots" / "a"
    unfinished = bot / ".unfinished"

    def read(folder):
        if folder == bot and unfinished.exists():
            message = "this bot has an unusable file"
            raise failure(message)
        return bot_files(folder)

    def change(game):
        if game == 1:
            unfinished.touch()
        elif game == 3:
            unfinished.unlink()

    monkeypatch.setattr(ladder_folder, "bot_files", read)
    _after_game(monkeypatch, change)
    assert main(["ladder", str(place), "--rounds", "3"]) == 0
    out = capsys.readouterr().out
    assert out.count("this bot has an unusable file") == 1
    assert "a: back" in out


def test_ctrl_c_stops_waiting_for_bots(place, monkeypatch, capsys):
    _take_every_bot_away(place, monkeypatch)

    def interrupted(_seconds):
        raise KeyboardInterrupt

    monkeypatch.setattr(ladder, "time", SimpleNamespace(monotonic=lambda: 0, sleep=interrupted))
    assert main(["ladder", str(place), "--rounds", "2"]) == 130
    assert "Waiting for" in capsys.readouterr().out


@pytest.mark.parametrize("failure", [BotFilesError, PermissionError])
def test_a_read_error_in_the_game_process_names_only_its_bot(place, monkeypatch, failure):
    task = _task(place)
    _use_game_process_in_place(monkeypatch)

    def read(folder):
        if folder == place / "bots" / "b":
            message = "the organiser changed a bot file"
            raise failure(message)
        return bot_files(folder)

    monkeypatch.setattr(run, "bot_files", read)
    with pytest.raises(BotGoneError) as error:
        ladder_game.play_apart(task, 120)
    assert error.value.bots == {"b"}
    assert not task.folder.exists()


@pytest.mark.skipif(sys.platform == "win32", reason="creating a symlink may need privileges")
def test_a_bot_py_link_to_itself_only_makes_that_bot_sit_out(place, monkeypatch, capsys):
    file = place / "bots" / "a" / "bot.py"
    source = file.read_text()

    def change(game):
        if game == 1:
            file.unlink()
            file.symlink_to("bot.py")
        elif game == 3:
            file.unlink()
            file.write_text(source)

    _after_game(monkeypatch, change)
    assert main(["ladder", str(place), "--rounds", "3"]) == 0
    out = capsys.readouterr().out
    assert "a: sitting out" in out
    assert "a: back" in out


def test_the_whole_bots_folder_can_go_away_and_back(place, monkeypatch, capsys):
    bots = place / "bots"
    hold = place / "hold"

    def change(game):
        if game == 1:
            bots.rename(hold)

    def returned(_seconds):
        hold.rename(bots)

    _after_game(monkeypatch, change)
    monkeypatch.setattr(ladder, "time", SimpleNamespace(monotonic=lambda: 0, sleep=returned))
    assert main(["ladder", str(place), "--rounds", "2"]) == 0
    assert "Waiting for" in capsys.readouterr().out


def test_touching_a_bot_does_not_hide_the_other_bots_failed_start(place, monkeypatch):
    task = _task(place)
    _use_game_process_in_place(monkeypatch)
    (place / "bots" / "b" / "bot.py").write_text("raise SystemExit(1)\n")
    touched = place / "bots" / "a" / "bot.py"

    def after(*args, **kwargs):
        report = play_match(*args, **kwargs)
        times = touched.stat()
        os.utime(touched, ns=(times.st_atime_ns, times.st_mtime_ns + 1_000_000_000))
        return report

    monkeypatch.setattr(run, "play_match", after)
    replay, result = ladder_game.play_apart(task, 120)
    assert replay is not None
    assert result.status == "void"
    assert [fault.seat for fault in result.faults] == [1]
    assert result.faults[0].step is None


def test_round_limit_counts_an_interrupted_round_when_a_gone_bot_is_back(place, monkeypatch):
    play = ladder_game.play_apart

    def interrupt(task, seconds):
        if list((place / "games").glob("*/replay.jsonl.gz")):
            raise KeyboardInterrupt
        return play(task, seconds)

    monkeypatch.setattr(ladder, "play_apart", interrupt)
    assert main(["ladder", str(place), "--rounds", "1"]) == 130
    with LadderStore(place / "ladder.sqlite", "take_stones", 2) as store:
        [game] = store.games()
        [entry] = [entry for entry in store.entries() if entry.name == game.players[0].entry]
        store.put_entry(entry.model_copy(update={"gone": True}))
    monkeypatch.setattr(ladder, "play_apart", play)
    assert main(["ladder", str(place), "--rounds", "1"]) == 0
    with LadderStore(place / "ladder.sqlite", "take_stones", 2) as store:
        assert store.last_round() == 1
        assert len(store.games()) == 2


def test_an_old_reason_is_reported_again_after_the_bot_was_usable(place):
    folder = LadderFolder(place)
    invalid = place / "bots" / "a" / "random.py"
    with LadderStore(folder.database, "take_stones", 2) as store:
        folder.refresh(store)
        for _ in range(2):
            invalid.touch()
            news = folder.refresh(store, starting=False)
            assert sum("hides Python's own module random" in line for line in news) == 1
            assert folder.refresh(store, starting=False) == []
            invalid.unlink()
            assert folder.refresh(store, starting=False) == ["a: back"]


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no limit for the size of a file")
def test_a_copy_that_does_not_fit_is_no_error_of_the_bot(place, monkeypatch):
    import resource  # noqa: PLC0415  # reason: Windows does not have it

    bot = LadderFolder(place).bot("a")
    (bot.folder / "data.bin").write_bytes(bytes(300_000))
    used = []

    def read(name):
        used.append(name)
        return read_bot(name)

    token = bot_reader.set(read)
    limits = resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (200_000, limits[1]))
    try:
        with pytest.raises(OSError, match="File too large"):
            run._copy(bot, place / "copy")
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, limits)
        bot_reader.reset(token)
    assert used == ["a"]


def test_the_bots_folder_can_be_a_file_for_a_moment(place):
    folder = LadderFolder(place)
    with LadderStore(folder.database, "take_stones", 2) as store:
        folder.refresh(store)
        folder.bots.rename(place / "hold")
        folder.bots.touch()
        assert folder.refresh(store, starting=False) == ["a: gone", "b: gone", "c: gone"]
        with pytest.raises(Problem, match="there is no folder"):
            folder.refresh(store)


def test_a_ranked_copy_write_error_is_still_fatal(place, monkeypatch):
    task = _task(place, ranked=True)
    _use_game_process_in_place(monkeypatch)

    def denied(_source, target):
        message = "cannot write the copy"
        raise PermissionError(13, message, target)

    monkeypatch.setattr(shutil, "copy", denied)
    with pytest.raises(Problem):
        ladder_game.play_apart(task, 120)
