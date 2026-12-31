"""A result and its pauses survive an interruption together."""

import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest
from made import entry
from test_ladder import result

from ergodiac.engine.ladder import Entry, Ladder, LadderError, LadderRules, LadderStore, NextGame

FIRST = NextGame(1, 1, 0, ("a", "b"))
SECOND = NextGame(1, 1, 1, ("b", "a"))


@pytest.fixture
def store(tmp_path: Path):
    with LadderStore(tmp_path / "ladder.sqlite", "kaboom", 2) as opened:
        for name in FIRST.seats:
            opened.put_entry(entry(name))
        opened.plan(1, [FIRST.seats])
        yield opened


def test_a_stop_before_pausing_rolls_back_the_third_failed_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    path = tmp_path / "ladder.sqlite"
    rules = LadderRules()
    with LadderStore(path, "kaboom", 2) as store:
        for name in FIRST.seats:
            store.put_entry(entry(name))
        ladder = Ladder(store, rules)
        for number in (1, 2):
            store.plan(number, [FIRST.seats])
            planned = replace(FIRST, round=number, block=number)
            assert ladder.add(result(planned, (0, "crash"))) == ()
        store.plan(3, [FIRST.seats])
        third = result(replace(FIRST, round=3, block=3), (0, "crash"))

        def stop(store: LadderStore, _entry: Entry, _most: int) -> list[bool]:
            assert store.games(3) == (third,)
            raise KeyboardInterrupt

        with monkeypatch.context() as patch:
            patch.setattr(LadderStore, "recent_starts", stop)
            with pytest.raises(KeyboardInterrupt):
                ladder.add(third)

    with LadderStore(path, "kaboom", 2) as reopened:
        ladder = Ladder(reopened, rules)
        assert len(reopened.games()) == 2
        assert not reopened.entries()[0].paused
        assert ladder.open_game() == replace(FIRST, round=3, block=3)
        assert ladder.add(third) == ("a",)

    with LadderStore(path, "kaboom", 2) as reopened:
        assert reopened.games(3) == (third,)
        assert reopened.entries()[0].paused


def test_a_game_after_a_failed_start_is_refused(store: LadderStore):
    failed = result(FIRST, (0, "crash"))
    store.add(failed)
    with pytest.raises(LadderError, match="block 1"):
        store.add(result(SECOND))
    assert store.games() == (failed,)


def test_game_one_cannot_be_kept_before_game_zero(store: LadderStore):
    with pytest.raises(LadderError, match="game 1"):
        store.add(result(SECOND))
    assert store.games() == ()


@pytest.mark.parametrize("repeats", [0, 2])
def test_a_host_fault_cannot_be_retried_beyond_the_budget(store: LadderStore, repeats: int):
    ladder = Ladder(store, LadderRules(repeats=repeats))
    add = store.add if repeats == 2 else ladder.add
    for attempt in range(repeats + 1):
        _ = add(result(FIRST, (None, "host_fault"), tag=f"-{attempt}"))
    assert ladder.open_game() == SECOND
    extra = result(FIRST, (None, "host_fault"), tag="-extra")
    with pytest.raises(LadderError, match="game 0"):
        add(extra)
    assert len(store.games()) == repeats + 1


def test_a_failed_start_outside_the_table_leaves_the_file_readable(store: LadderStore):
    ladder = Ladder(store, LadderRules())
    with pytest.raises(LadderError, match="seat 2 is outside"):
        ladder.add(result(FIRST, (2, "crash")))
    assert store.games() == ()
    assert ladder.leaderboard() == ()
    assert ladder.open_game() == FIRST


def test_a_saved_late_game_can_still_be_read_without_reopening_its_block(tmp_path: Path):
    path = tmp_path / "ladder.sqlite"
    seats = ("a", "b", "c")
    first = NextGame(1, 1, 0, seats)
    late = result(NextGame(1, 1, 1, ("c", "a", "b")))
    failed = result(first, (0, "crash"))
    with LadderStore(path, "kaboom", 3) as store:
        for name in seats:
            store.put_entry(entry(name))
        store.plan(1, [seats])
        store.add(failed)
    # Model a file written before the store checked the order of games.
    with sqlite3.connect(path) as db:
        _ = db.execute(
            "INSERT INTO games VALUES (NULL, ?, ?, ?, ?, ?)",
            (late.block, late.game, 0, late.match_id, late.model_dump_json()),
        )
    db.close()

    with LadderStore(path, "kaboom", 3) as store:
        ladder = Ladder(store, LadderRules())
        assert store.games() == (failed, late)
        assert {line.entry.name: line.games for line in ladder.leaderboard()} == {
            "a": 2,
            "b": 1,
            "c": 1,
        }
        assert ladder.open_game() is None


def test_a_saved_failed_start_outside_the_table_does_not_hide_its_leaderboard(tmp_path: Path):
    path = tmp_path / "ladder.sqlite"
    with LadderStore(path, "kaboom", 2) as store:
        for name in FIRST.seats:
            store.put_entry(entry(name))
        store.plan(1, [FIRST.seats])
        store.add(result(FIRST))
    bad = result(SECOND, (2, "crash"))
    with sqlite3.connect(path) as db:
        _ = db.execute(
            "INSERT INTO games VALUES (NULL, ?, ?, ?, ?, ?)",
            (bad.block, bad.game, 0, bad.match_id, bad.model_dump_json()),
        )
    db.close()

    with LadderStore(path, "kaboom", 2) as store:
        assert store.games()[-1] == bad
        ladder = Ladder(store, LadderRules())
        assert {line.entry.name: line.games for line in ladder.leaderboard()} == {"a": 1, "b": 1}
        assert store.recent_starts(store.entries()[0], 5) == [False]
