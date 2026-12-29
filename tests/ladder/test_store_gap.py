from dataclasses import replace
from pathlib import Path

import pytest
from test_ladder import result, start, upcoming

from ergodiac.engine.ladder import LadderError


def test_the_first_game_after_the_block_is_refused(tmp_path: Path):
    ladder = start(tmp_path / "x.ladder", "ab")
    planned = upcoming(ladder)  # Two players, so this block has the games 0 and 1.
    with pytest.raises(LadderError, match="is not planned"):
        ladder.add(result(replace(planned, game=2)))
