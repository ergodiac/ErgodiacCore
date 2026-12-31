"""The code of the guide for Kaboom bots also works before the first card is placed."""

import re
from pathlib import Path

from ergodiac.core.local import new_game
from ergodiac.games.kaboom import Kaboom
from ergodiac.sdk import Request

GUIDE = (Path(__file__).parents[2] / "docs/kaboom-bot.md").read_text(encoding="utf-8")


def test_the_code_of_the_guide_works_on_the_first_request():
    (code,) = re.findall(r"```python\n(.*?)```", GUIDE, re.DOTALL)
    game = new_game(Kaboom, players=2)
    names = {"request": Request(observation=game.observe(1), legal=[])}
    assert names["request"].observation["pile"] == []

    exec(code, names)  # noqa: S102  # reason: it is our own guide

    assert names["target"] is None
