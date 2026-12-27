"""The guide for Kaboom bots: what it says is true."""

import re
from pathlib import Path

import pytest

from ergodiac.core.local import new_game
from ergodiac.games.kaboom import Kaboom
from ergodiac.sdk import Request

ROOT = Path(__file__).parents[2]
GUIDE = (ROOT / "docs/kaboom-bot.md").read_text(encoding="utf-8")
RULES = (ROOT / "specs/games/kaboom.md").read_text(encoding="utf-8")
EXAMPLE = (ROOT / "examples/kaboom_bot/bot.py").read_text(encoding="utf-8")


def phases(text):
    """Return the names in the first column of the table that starts with the phases."""
    table = text.split("| Phase |")[1].split("\n\n")[0]
    return {
        name
        for line in table.splitlines()[2:]
        for name in re.findall(r"`(\w+)`", line.split("|")[1])
    }


def test_the_guide_and_the_example_know_every_phase():
    assert phases(GUIDE) == phases(RULES)
    assert set(re.findall(r"def act_(\w+)", EXAMPLE)) == phases(RULES)


def test_the_code_of_the_guide_works():
    (code,) = re.findall(r"```python\n(.*?)```", GUIDE, re.DOTALL)
    game = new_game(Kaboom, players=2)
    game.match.table.pile.append("Ks")
    names = {"request": Request(observation=game.observe(1), legal=[])}
    exec(code, names)  # noqa: S102  # reason: it is our own guide

    assert names["mine"] == [0, 1, 2, 3, 4, 5]
    assert names["target"] == "Ks"
    assert names["known"] == {}


@pytest.mark.parametrize("path", re.findall(r"\]\(([^)#]+)\)", GUIDE))
def test_the_links_lead_somewhere(path):
    assert (ROOT / "docs" / path).exists()
