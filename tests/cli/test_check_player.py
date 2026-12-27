"""The option `--player` of `ergodiac check`."""

import importlib
import json
import sys

import pytest

from ergodiac.cli import main
from ergodiac.cli.find import find_player

QUICK = ["--set", "stones=5", "--matches", "5"]
PLAYERS = """

def sensible(request):
    return {"kind": "take", "count": request.observation["stones"] % 4 or 1}


def greedy(request):
    return {"kind": "take", "count": 9}


def broken(request):
    return request.observation["rocks"]


WORD = "take"
"""


@pytest.fixture
def players(tmp_path, monkeypatch):
    """Write the players to a file, and forget its module afterwards."""
    monkeypatch.setattr(sys, "path", [*sys.path])
    (tmp_path / "stone_players.py").write_text(PLAYERS)
    yield f"{tmp_path / 'stone_players.py'}"
    sys.modules.pop("stone_players", None)
    importlib.invalidate_caches()


def test_a_player_makes_moves(players, capsys):
    player = f"{players}:sensible"
    assert main(["check", "take_stones", *QUICK, "--player", player, "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["passed"] is True
    # The file is known by now, so its module can be named as well.
    assert find_player("stone_players:sensible") is find_player(player)


@pytest.mark.parametrize(
    ("name", "words"),
    [
        ("greedy", ["the player is wrong, not the game", '"count": 9} is not legal']),
        ("broken", ["the player is wrong, not the game", "KeyError: 'rocks'", "in broken"]),
        ("missing", ["has no function called 'missing'"]),
        ("WORD", ["has no function called 'WORD'"]),
    ],
)
def test_a_wrong_player_gets_a_message(players, capsys, name, words):
    assert main(["check", "take_stones", *QUICK, "--player", f"{players}:{name}"]) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("ergodiac check: ")
    for word in words:
        assert word in err


@pytest.mark.parametrize(
    ("arguments", "words"),
    [
        (["--player", "sensible"], "--player needs a file and a function"),
        (["--player", "missing.py:sensible"], "there is no file"),
        (["--player", "no_such_module:sensible"], "cannot be loaded"),
    ],
)
def test_a_wrong_option_gets_a_message(capsys, arguments, words):
    assert main(["check", "take_stones", *arguments]) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert words in err
