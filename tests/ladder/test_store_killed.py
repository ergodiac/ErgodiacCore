"""A ladder whose process ends at once, without any clean-up, loses no pause."""

import subprocess
import sys
from dataclasses import replace
from pathlib import Path

from made import entry
from test_ladder import result

from ergodiac.engine.ladder import Ladder, LadderRules, LadderStore, NextGame

GAME = NextGame(1, 1, 0, ("a", "b"))
CHILD = """
import os, sys
from pathlib import Path
from ergodiac.engine.ladder import GameResult, Ladder, LadderRules, LadderStore

LadderStore.recent_starts = lambda *_: os._exit(9)
with LadderStore(Path(sys.argv[1]), "kaboom", 2) as store:
    Ladder(store, LadderRules()).add(GameResult.model_validate_json(sys.argv[2]))
"""


def test_a_process_that_ends_while_pausing_keeps_neither_the_game_nor_the_pause(tmp_path: Path):
    path = tmp_path / "ladder.sqlite"
    games = [replace(GAME, round=number, block=number) for number in (1, 2, 3)]
    failed = [result(game, (0, "crash")) for game in games]
    with LadderStore(path, "kaboom", 2) as store:
        for name in GAME.seats:
            store.put_entry(entry(name))
        for game in games:
            store.plan(game.round, [game.seats])
        for one in failed[:2]:
            assert Ladder(store, LadderRules()).add(one) == ()

    child = [sys.executable, "-c", CHILD, str(path), failed[2].model_dump_json()]
    ended = subprocess.run(child, check=False, capture_output=True, text=True, timeout=60)
    assert ended.returncode == 9, ended.stderr

    with LadderStore(path, "kaboom", 2) as store:
        ladder = Ladder(store, LadderRules())
        assert len(store.games()) == 2
        assert not store.entries()[0].paused
        assert ladder.open_game() == games[2]
        assert ladder.add(failed[2]) == ("a",)
