"""A game is kept only if it has a score for each player."""

from pathlib import Path

import pytest
from made import entry, game

from ergodiac.engine.ladder import LadderError, LadderStore


@pytest.mark.parametrize("scores", [(5.0, 1.0), (5.0, 1.0, 0.0, 9.0)])
def test_the_number_of_scores_must_fit_the_players(tmp_path: Path, scores: tuple[float, ...]):
    with LadderStore(tmp_path / "ladder.sqlite", "kaboom", 3) as store:
        for name in "abc":
            store.put_entry(entry(name))
        store.plan(1, [("a", "b", "c")])
        with pytest.raises(LadderError, match=f"{len(scores)} scores do not fit the 3 players"):
            store.add(game("abc", scores=scores))
        assert store.games() == ()
        store.add(game("abc", scores=(5.0, 1.0, 0.0)))
        assert len(store.games()) == 1
