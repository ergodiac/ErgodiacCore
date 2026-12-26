"""`ergodiac check`."""

import importlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from ergodiac.cli import main

ROOT = Path(__file__).parents[2]
QUICK = ["--set", "stones=5", "--matches", "5"]
BROKEN = '''
"""A game that never ends."""

from ergodiac.games.take_stones import TakeStones


class Endless(TakeStones):
    def is_over(self):
        print("\\x1b[2J a message from the game")
        return False
'''

FREE = '''
"""The checker cannot guess the fields of this game."""

from ergodiac.core.env import allow_any
from ergodiac.games.take_stones import TakeStones


class SecretWord(TakeStones):
    def legal(self, seat):
        return [allow_any("take")]

    def default_action(self, seat):
        return {"kind": "take"}

    def refuse(self, seat, action):
        return None if action in ({"kind": "take"}, GOOD) else "say the word"

    def apply(self, turn):
        for action in turn.actions.values():
            action.setdefault("count", 1)
        super().apply(turn)


GOOD = {"kind": "take", "word": "please", "count": 1}
'''


@pytest.fixture
def clean_imports(monkeypatch):
    """Forget the modules and folders that a test adds."""
    monkeypatch.setattr(sys, "path", [*sys.path])
    before = set(sys.modules)
    yield
    for name in set(sys.modules) - before:
        del sys.modules[name]
    importlib.invalidate_caches()


def test_a_good_game_passes(capsys):
    assert main(["check", "take_stones", *QUICK]) == 0
    assert capsys.readouterr().out.startswith("take_stones, rules version 1: passed.")


def test_the_report_as_json(capsys):
    assert main(["check", "take_stones", "--json", *QUICK]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["stable"] is False
    assert report["passed"] is True
    assert report["findings"] == []
    assert report["counted"]["answers"] > 0


def test_a_broken_game_fails(tmp_path, capsys, clean_imports):
    file = tmp_path / "endless_game.py"
    file.write_text(BROKEN)
    assert main(["check", f"{file}:Endless", "--json", *QUICK]) == 1
    report = json.loads(capsys.readouterr().out)  # What the game printed is not in it.
    assert report["passed"] is False
    finding = report["findings"][0]
    assert finding["message"]
    assert {"players", "seed", "replies", "note"} == set(finding["steps"])
    assert main(["check", f"{file}:Endless", *QUICK]) == 1
    out = capsys.readouterr().out
    assert "FAILED" in out
    assert "a message from the game" not in out


def test_a_game_with_free_actions_needs_examples(tmp_path, capsys, clean_imports):
    file = tmp_path / "secret_word.py"
    file.write_text(FREE)
    actions = tmp_path / "actions.json"
    # Some editors on Windows write a mark at the start.
    actions.write_text('[{"kind": "take", "word": "please", "count": 1}]', encoding="utf-8-sig")
    command = ["check", f"{file}:SecretWord", *QUICK]
    assert main(command) == 1
    assert "did not pass" in capsys.readouterr().out
    assert main([*command, "--examples", str(actions)]) == 0


@pytest.mark.parametrize(
    ("arguments", "words"),
    [
        (["no_such_game"], "there is no game called"),
        (["take_stones", "--set", "stones"], "--set needs a name and a value"),
        (["take_stones", "--set", "stones=many"], "stones"),
        (["take_stones", "--set", "pebbles=3"], "pebbles"),
        (["take_stones", "--matches", "0"], "matches must be at least 1"),
        (["take_stones", "--examples", "missing.json"], "cannot be read"),
        (["take_stones", "--examples", "wrong.json"], "is not JSON"),
        (["take_stones", "--examples", "text.json"], "needs a list of actions"),
    ],
)
def test_wrong_arguments_get_a_message(tmp_path, monkeypatch, capsys, arguments, words):
    monkeypatch.chdir(tmp_path)
    Path("wrong.json").write_text("[")
    Path("text.json").write_text('["take"]')
    assert main(["check", *arguments]) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("ergodiac check: ")
    assert words in err


def test_without_hypothesis_it_says_how_to_install_it():
    code = (
        "import sys; sys.modules['hypothesis'] = None; from ergodiac.cli import main; "
        "sys.exit(main(sys.argv[1:]))"
    )
    command = [sys.executable, "-c", code, "check"]
    result = subprocess.run([*command, "take_stones"], capture_output=True, text=True, check=False)
    assert result.returncode == 2
    assert 'pip install "ergodiac-engine[check]"' in result.stderr
    assert "Traceback" not in result.stderr
    helped = subprocess.run([*command, "--help"], capture_output=True, text=True, check=False)
    assert helped.returncode == 0
    assert "not stable yet" in helped.stdout
