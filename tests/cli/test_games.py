"""Finding games, and `ergodiac games`."""

import importlib
import importlib.metadata
import subprocess
import sys
from pathlib import Path

import pytest

from ergodiac.cli import find, main
from ergodiac.cli.find import find_game, game_names
from ergodiac.cli.problem import Problem
from ergodiac.engine.check import check_game

EXAMPLES = Path(__file__).parents[2] / "examples"
SMALL = ["kuhn_poker", "sealed_bid", "take_stones"]


@pytest.fixture
def clean_imports(monkeypatch):
    """Forget the modules and folders that a test adds."""
    monkeypatch.setattr(sys, "path", [*sys.path])
    before = set(sys.modules)
    yield
    for name in set(sys.modules) - before:
        del sys.modules[name]
    importlib.invalidate_caches()


@pytest.mark.parametrize("name", SMALL)
def test_the_small_games_are_installed_as_they_are_in_the_examples(name):
    game = find_game(name)
    assert game.properties.name == name
    assert game.__module__ == f"ergodiac.games.{name}"
    file = sys.modules[game.__module__].__file__
    assert file is not None
    assert Path(file).read_text("utf-8") == (EXAMPLES / f"{name}.py").read_text("utf-8")


def test_an_installed_game_can_be_checked():
    assert check_game(find_game("take_stones"), {"stones": 5}, matches=5).passed


def test_a_game_of_another_installed_package_is_found(tmp_path, monkeypatch, clean_imports, capsys):
    about = tmp_path / "other_game-1.0.dist-info"
    about.mkdir()
    (about / "METADATA").write_text("Metadata-Version: 2.1\nName: other-game\nVersion: 1.0\n")
    (about / "entry_points.txt").write_text(
        "[ergodiac.games]\nother = other_game:TakeStones\nbroken = other_missing:Game\n"
    )
    (tmp_path / "other_game.py").write_text((EXAMPLES / "take_stones.py").read_text("utf-8"))
    monkeypatch.syspath_prepend(tmp_path)
    assert set(game_names()) >= {*SMALL, "other", "broken"}
    assert find_game("other").__module__ == "other_game"
    # One broken game does not hide the others.
    assert main(["games"]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert any(line.startswith("broken ") and "does not work" in line for line in lines)
    assert any(line.startswith("take_stones ") and "2 players" in line for line in lines)


def test_two_packages_with_the_same_name_for_a_game_are_named(monkeypatch):
    points = [
        importlib.metadata.EntryPoint("same", f"{package}:Game", find.GROUP)
        for package in ("one", "two")
    ]
    monkeypatch.setattr(find, "entry_points", lambda group: points)
    assert game_names() == ["same"]
    with pytest.raises(Problem, match=r"one:Game.*two:Game"):
        _ = find_game("same")


def test_a_wrong_name_lists_the_right_ones(capsys):
    assert main(["games", "take_stone"]) == 2
    error = capsys.readouterr().err
    assert error.startswith("ergodiac games: there is no game called 'take_stone'")
    assert all(name in error for name in SMALL)


def test_a_game_in_a_file_is_found(tmp_path, clean_imports):
    (tmp_path / "game_helper.py").write_text("MOST = 3\n")
    source = "from game_helper import MOST\n" + (EXAMPLES / "take_stones.py").read_text("utf-8")
    file = tmp_path / "my_stones.py"
    file.write_text(source)
    game = find_game(f"{file}:TakeStones")
    assert game.__name__ == "TakeStones"
    # The checker starts a new process, which must find the file as well.
    assert check_game(game, {"stones": 5}, matches=5).passed


@pytest.mark.parametrize(
    ("place", "words"),
    [
        ("nowhere.py:Game", "there is no file"),
        ("good.py", "good.py:MyGame"),
        ("good.py:Wrong", "Its games: TakeStones"),
        ("good.py:Environment", "Its games: TakeStones"),
        ("json.py:TakeStones", "another module called json"),
        ("odd-name.v2.py:TakeStones", "Rename"),
        ("wrong.py:Game", "ZeroDivisionError"),
        ("syntax.py:Game", "SyntaxError"),
        ("leaves.py:Game", "SystemExit"),
    ],
)
def test_a_wrong_place_gets_a_clear_message(tmp_path, monkeypatch, clean_imports, place, words):
    monkeypatch.chdir(tmp_path)
    example = (EXAMPLES / "take_stones.py").read_text("utf-8")
    for name in ("good.py", "json.py", "odd-name.v2.py"):
        Path(name).write_text(example)
    Path("wrong.py").write_text("answer = 1 / 0\n")
    Path("syntax.py").write_text("def (:\n")
    Path("leaves.py").write_text("raise SystemExit\n")
    with pytest.raises(Problem) as problem:
        _ = find_game(place)
    assert words in str(problem.value)
    assert "find.py" not in str(problem.value)


def test_the_list_has_every_game(capsys):
    assert main(["games"]) == 0
    out = capsys.readouterr().out
    assert "take_stones  2 players. Take stones: two players take turns" in out
    assert "sealed_bid " in out


@pytest.mark.parametrize("name", SMALL)
def test_a_game_is_explained(name, capsys):
    assert main(["games", name]) == 0
    out = capsys.readouterr().out
    assert out.startswith(f"{name}, rules version 1, 2 players\n")
    assert "request.observation = {" in out
    assert "An answer: {" in out


def test_the_explanation_names_the_settings_and_what_a_bot_gets(capsys):
    _ = main(["games", "take_stones"])
    out = capsys.readouterr().out
    assert "stones = 15  Stones on the table at the start." in out
    assert 'request.legal = [{"kind": "take", "fields": {"count": {"min": 1, "max": 3,' in out


def test_help_does_not_load_the_library():
    code = (
        "import sys\nfrom ergodiac.cli import main\n"
        "try:\n    main(['--help'])\nexcept SystemExit:\n    pass\n"
        "print([m for m in sys.modules if m.startswith(('pydantic', 'ergodiac.core'))])"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], check=True, capture_output=True, text=True
    )
    assert "games" in result.stdout
    assert result.stdout.splitlines()[-1] == "[]"
