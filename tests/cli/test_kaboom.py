"""Kaboom with real programs: the example bot, one that is slow and one that crashes."""

import json
import shutil
from pathlib import Path

import pytest

from ergodiac.cli import main

EXAMPLE = Path(__file__).parents[2] / "examples/kaboom_bot"

pytestmark = pytest.mark.usefixtures("allowance")


@pytest.fixture
def example(folder):
    shutil.copytree(EXAMPLE, folder / "kaboom_bot", ignore=shutil.ignore_patterns("__pycache__"))
    return "kaboom_bot"


def test_the_example_bot_beats_random(example, capsys):
    status = main(["match", "kaboom", example, "random", "--matches", "4", "--seed", "1", "--json"])

    found = json.loads(capsys.readouterr().out)
    assert status == 0
    assert [(bot["name"], bot["won"]) for bot in found["bots"]] == [
        ("kaboom_bot", 4),
        ("random", 0),
    ]


def test_a_slow_and_a_crashing_bot_do_not_stop_the_others(example, bot, allowance, capsys):
    allowance(300)
    slow = bot("slow", "import time", "time.sleep(1.5)", "return request.random_action()")
    crash = bot("crash", "import os", "os._exit(3)")

    status = main(["match", "kaboom", example, slow, crash, example, "--seed", "1", "--json"])

    out, err = capsys.readouterr()
    assert status == 0, err
    (match,) = json.loads(out)["matches"]
    assert match["status"] == "completed"
    assert match["outcome"]["forfeits"] == [1, 2]
    assert match["outcome"]["ranks"] in ([1, 3, 3, 2], [2, 3, 3, 1], [1, 3, 3, 1])
    # The engine leaves it to the game what a lost move costs. Here, 12 in a row end it.
    codes = [failure["code"] for failure in match["failures"] if failure["seat"] == 1]
    assert codes == ["timeout"] * 12
