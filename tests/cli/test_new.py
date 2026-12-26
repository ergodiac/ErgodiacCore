"""`ergodiac new`, and the names that a bot and its files cannot have."""

import ast
import subprocess
import sys
from pathlib import Path

import pytest

from ergodiac.cli import main
from ergodiac.cli.bots import check_files, check_name
from ergodiac.cli.problem import Problem


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_a_bot_is_created_with_the_next_steps(capsys):
    assert main(["new", "mybot", "--game", "take_stones"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        f"Created {Path('mybot/bot.py')}. It plays random legal moves.",
        "The rules:  ergodiac games take_stones",
        "Play it:    ergodiac match take_stones mybot",
    ]
    source = Path("mybot/bot.py").read_text("utf-8")
    assert ast.get_docstring(ast.parse(source)) == "mybot, a bot for take_stones."


def test_a_game_is_not_needed(capsys):
    assert main(["new", "mybot"]) == 0
    assert "ergodiac match GAME mybot" in capsys.readouterr().out
    assert Path("mybot/bot.py").read_text("utf-8").startswith('"""mybot, a bot."""\n')


def test_a_bot_can_be_created_in_another_folder(capsys):
    Path("my bots").mkdir()
    assert main(["new", "my bots/ada"]) == 0
    assert Path("my bots/ada/bot.py").is_file()
    assert f'match GAME "{Path("my bots/ada")}"' in capsys.readouterr().out


@pytest.mark.parametrize(
    "name",
    [
        *("", ".", "..", "my bot", "1st", "-x/..", "bot.py", "müller", "a" * 51),
        *("con", "Com1", "matches", "random", "Random", "json", "ergodiac"),
    ],
)
def test_a_bad_name_is_refused(name, folder, capsys):
    assert main(["new", "--", name]) == 2
    assert "cannot be called" in capsys.readouterr().err
    assert not list(folder.iterdir())


@pytest.mark.parametrize("name", ["mybot", "Ada-2", "my_random", "test", "a" * 50])
def test_a_good_name_is_accepted(name):
    check_name(name)


def test_an_unknown_game_creates_nothing(folder, capsys):
    assert main(["new", "mybot", "--game", "chess"]) == 2
    assert "no game called 'chess'" in capsys.readouterr().err
    assert not list(folder.iterdir())


def test_nothing_is_overwritten(capsys):
    Path("mybot").mkdir()
    Path("mybot/bot.py").write_text("mine")
    Path("file").write_text("mine")
    for name in ("mybot", "file"):
        assert main(["new", name]) == 2
        assert "exists already" in capsys.readouterr().err
    Path("empty").mkdir()
    assert main(["new", "empty"]) == 2
    assert not list(Path("empty").iterdir())
    assert Path("mybot/bot.py").read_text() == "mine"
    assert [path.name for path in Path("mybot").iterdir()] == ["bot.py"]


def test_a_missing_folder_is_named(capsys):
    assert main(["new", "nowhere/mybot"]) == 2
    assert "the folder nowhere does not exist. Create it first" in capsys.readouterr().err
    assert not Path("nowhere").exists()


def test_files_that_hide_a_module_are_refused(folder):
    (folder / "bot.py").write_text("")
    (folder / "helper.py").write_text("")
    (folder / "json").mkdir()  # Without an __init__.py it hides nothing.
    check_files(folder)
    (folder / "json/__init__.py").write_text("")
    with pytest.raises(Problem, match="hides Python's own module json"):
        check_files(folder)
    (folder / "json/__init__.py").unlink()
    (folder / "random.py").write_text("")
    with pytest.raises(Problem, match=r"Rename it, such as to my_random"):
        check_files(folder)


def test_every_name_of_a_module_is_refused():
    for name in sys.stdlib_module_names:
        with pytest.raises(Problem):
            check_name(name)


def test_the_folder_itself_is_no_name(capsys):
    assert main(["new", "."]) == 2
    assert "give the name of a new folder, such as mybot" in capsys.readouterr().err


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has another shell")
@pytest.mark.parametrize(
    "name", ["my bots", "$HOME", "it's", 'a "b" c', "a;b", "a\\b", "c&d", "~e"]
)
def test_the_next_step_can_be_copied(name, folder, capsys):
    (folder / name).mkdir()
    assert main(["new", f"{name}/ada"]) == 0
    line = capsys.readouterr().out.splitlines()[-1].partition("ergodiac")[2]
    shown = subprocess.run(
        ["/bin/sh", "-c", f"printf '%s\\n' {line}"], capture_output=True, text=True, check=True
    )
    assert shown.stdout.splitlines() == ["match", "GAME", f"{name}/ada"]
