"""Match faults, ladder progression and results reopened from SQLite."""

import io
from collections.abc import Iterator
from pathlib import Path

import pytest
from scripted import Script, Scripted, Written, good
from test_match import CLOCK, Kept, Turns

from ergodiac.core.local import connect
from ergodiac.core.models import JsonObject
from ergodiac.core.replay import Fault, Replay, ReplayError, Result, Seeds
from ergodiac.core.replay_file import ReplayWriter, read_replay
from ergodiac.engine.ladder import (
    Entry,
    GameResult,
    Ladder,
    LadderRules,
    LadderStore,
    NextGame,
    points,
)
from ergodiac.engine.ladder import Player as LadderPlayer
from ergodiac.engine.match import BotVersion, MatchSettings, play_match

VERSION = "a" * 64
RULES = LadderRules(failed_in_a_row=1, repeats=1)


def store_at(path: Path) -> LadderStore:
    return LadderStore(path, "turns", 2)


@pytest.fixture
def ladder(tmp_path: Path) -> Iterator[Ladder]:
    with store_at(tmp_path / "ladder.sqlite") as store:
        for name in ("a", "b"):
            store.put_entry(Entry(name=name, author=name, version=VERSION))
        store.plan(1, [("a", "b")])
        yield Ladder(store, RULES)


def crash_on(kind: str, step: int = 0) -> Script:
    def bot(message: JsonObject) -> Iterator[tuple[float, Written]]:
        if message["type"] == kind and message.get("step", 0) == step:
            yield 1, "exited"
        else:
            yield from good(message)

    return bot


def play(
    game: NextGame, attempt: int, bot: Script, environment: type[Turns] = Turns
) -> tuple[GameResult, Replay]:
    match_id = f"match-{attempt}"
    players = tuple(LadderPlayer(entry=name, version=VERSION) for name in game.seats)
    settings = MatchSettings(
        match_id=match_id,
        game_version="1",
        bots=tuple(BotVersion(name=p.entry, version_hash=p.version) for p in players),
        clock=CLOCK,
    )
    file = Kept()
    report = play_match(settings, connect(environment, None), Scripted(bot, good), file)
    replay = read_replay(io.BytesIO(file.data))
    assert replay.verdict == "complete"
    assert replay.header is not None
    assert replay.result == report.result
    return GameResult(
        match_id=match_id,
        round=game.round,
        block=game.block,
        game=game.game,
        players=players,
        rules_version=1,
        higher_score_wins=True,
        result=report.result,
        header=replay.header,
    ), replay


def fail_first_finish(monkeypatch: pytest.MonkeyPatch) -> None:
    finish = ReplayWriter.finish

    def fail(self: ReplayWriter, result: Result, seeds: Seeds | None = None) -> None:
        if not any(fault.code == "host_fault" for fault in result.faults):
            raise ReplayError("could not write the result")
        finish(self, result, seeds)

    monkeypatch.setattr(ReplayWriter, "finish", fail)


def assert_no_result(ladder: Ladder, game: GameResult) -> None:
    assert game.failed_starts == ()
    assert points(game) == {}
    assert ladder.add(game) == ()
    assert ladder.leaderboard() == ()
    for entry in ladder.store.entries():
        assert not entry.paused
        assert ladder.store.recent_starts(entry, 20) == []


def test_a_completed_game_keeps_points_after_a_crash(ladder: Ladder) -> None:
    game, _ = play(NextGame(1, 1, 0, ("a", "b")), 1, crash_on("act"))
    assert game.result.faults == (Fault(seat=0, code="crash", step=0),)
    assert game.result.status == "completed"
    assert points(game) == {0: 0.0, 1: 1.0}
    assert ladder.add(game) == ()
    assert [ladder.store.recent_starts(entry, 20) for entry in ladder.store.entries()] == [
        [False],
        [False],
    ]
    assert ladder.open_game() == NextGame(1, 1, 1, ("b", "a"))


@pytest.mark.parametrize("step", [0, 1])
def test_a_crash_followed_by_a_game_error_advances(ladder: Ladder, step: int) -> None:
    class Broken(Turns):
        def apply(self, turn):
            super().apply(turn)
            if self.turns == step + 1:
                raise ValueError("the game failed")

    game, _ = play(NextGame(1, 1, 0, ("a", "b")), 1, crash_on("act", step), Broken)
    assert game.result.faults == (
        Fault(seat=0, code="crash", step=step),
        Fault(seat=None, code="game_error", step=step),
    )
    assert_no_result(ladder, game)
    assert ladder.open_game() == NextGame(1, 1, 1, ("b", "a"))


def test_a_crash_followed_by_a_host_fault_uses_the_retry_budget(
    ladder: Ladder, monkeypatch: pytest.MonkeyPatch
) -> None:
    fail_first_finish(monkeypatch)
    first = NextGame(1, 1, 0, ("a", "b"))
    seeds: set[str] = set()
    for attempt in (1, 2):
        assert ladder.open_game() == first
        game, replay = play(first, attempt, crash_on("act"))
        assert game.result.faults == (
            Fault(seat=0, code="crash", step=0),
            Fault(seat=None, code="host_fault", step=12),
        )
        assert replay.seeds is not None
        seeds.add(replay.seeds.master_seed)
        assert_no_result(ladder, game)
    assert len(seeds) == 2
    assert [(game.match_id, game.game) for game in ladder.store.games()] == [
        ("match-1", 0),
        ("match-2", 0),
    ]
    assert ladder.open_game() == NextGame(1, 1, 1, ("b", "a"))


def test_a_failed_handshake_counts_only_on_a_retry_without_a_host_fault(
    ladder: Ladder, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = NextGame(1, 1, 0, ("a", "b"))
    bot = crash_on("hello")
    crash = Fault(seat=0, code="crash")
    with monkeypatch.context() as patch:
        fail_first_finish(patch)
        game, replay = play(first, 1, bot)
        assert not replay.steps
        assert game.result.faults == (crash, Fault(seat=None, code="host_fault"))
        assert_no_result(ladder, game)
    assert ladder.open_game() == first

    retry, next_replay = play(first, 2, bot)
    assert not next_replay.steps
    assert replay.seeds is not None
    assert next_replay.seeds is not None
    assert replay.seeds.master_seed != next_replay.seeds.master_seed
    assert retry.result.faults == (crash,)
    assert retry.failed_starts == (0,)
    assert points(retry) == {0: 0.0}
    assert ladder.add(retry) == ("a",)
    a, b = ladder.store.entries()
    assert a.paused
    assert not b.paused
    assert ladder.store.recent_starts(a, 20) == [True]
    assert ladder.store.recent_starts(b, 20) == []
    assert ladder.open_game() is None


@pytest.mark.parametrize(("code", "next_number"), [("host_fault", 0), ("game_error", 1)])
def test_a_saved_mixed_result_does_not_count_but_a_saved_pause_stays(
    tmp_path: Path, code: str, next_number: int
) -> None:
    path = tmp_path / "saved.sqlite"
    first = NextGame(1, 1, 0, ("a", "b"))
    game, _ = play(first, 1, crash_on("hello"))
    mixed = game.model_copy(
        update={
            "result": Result(
                status="void",
                outcome=None,
                faults=(*game.result.faults, Fault(seat=None, code=code)),
            )
        }
    )
    with store_at(path) as store:
        store.put_entry(Entry(name="a", author="a", version=VERSION, paused=True))
        store.put_entry(Entry(name="b", author="b", version=VERSION))
        store.plan(1, [first.seats])
        store.add(mixed)

    with store_at(path) as store:
        ladder = Ladder(store, RULES)
        [saved] = store.games()
        assert saved == mixed
        a, b = store.entries()
        assert a.paused
        assert not b.paused
        assert points(saved) == {}
        assert store.recent_starts(a, 20) == store.recent_starts(b, 20) == []
        assert ladder.leaderboard() == ()
        seats = ("a", "b") if next_number == 0 else ("b", "a")
        assert ladder.open_game() == NextGame(1, 1, next_number, seats)
        ladder.resume("a")
        assert not store.entries()[0].paused


@pytest.mark.parametrize("step", [0, 1])
def test_a_saved_seated_fault_with_a_step_is_during_play(ladder: Ladder, step: int) -> None:
    game, _ = play(NextGame(1, 1, 0, ("a", "b")), 1, crash_on("act", step))
    void = game.model_copy(
        update={"result": Result(status="void", outcome=None, faults=game.result.faults)}
    )
    assert_no_result(ladder, void)
    assert ladder.open_game() == NextGame(1, 1, 1, ("b", "a"))
