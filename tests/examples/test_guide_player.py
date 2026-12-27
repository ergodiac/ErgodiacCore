"""The player in the guide for authors of games works."""

import re
from pathlib import Path
from typing import Any

import take_stones

from ergodiac.core.boundary import Request
from ergodiac.engine.check import check_game

GUIDE = (Path(__file__).parents[2] / "docs/writing-a-game.md").read_text(encoding="utf-8")


def test_the_player_in_the_guide_works():
    [code] = re.findall(r"^```python\n(def sensible\(.*?)^```$", GUIDE, re.MULTILINE | re.DOTALL)
    given: dict[str, Any] = {}

    def check(game: type[take_stones.TakeStones], **options: object) -> None:
        # The guide may ask for a long run. This one is short.
        given.update(options, game=game)

    names = {**vars(take_stones), "Request": Request, "check_game": check}
    exec(code, names)  # noqa: S102  # reason: the code is in our own guide
    report = check_game(given["game"], player=given["player"], matches=5)
    assert report.passed, str(report)
