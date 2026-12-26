"""Finds a game by its name, or by the place of its file."""

import re
import sys
import traceback
from importlib import import_module
from importlib.metadata import EntryPoint, entry_points
from pathlib import Path
from types import ModuleType
from typing import cast

from ergodiac.cli.problem import Problem
from ergodiac.core.env import Environment
from ergodiac.core.env.game import GameClass

__all__ = ["GROUP", "find_game", "game_names", "printable"]

GROUP = "ergodiac.games"
"""The group of entry points in which a package announces its games."""

_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def printable(text: str) -> str:
    """Replace what could change the terminal, such as its colours. Lines and tabs stay."""
    return _CONTROL.sub("\N{REPLACEMENT CHARACTER}", text.replace("\r\n", "\n"))


def _announced() -> dict[str, dict[str, EntryPoint]]:
    """Return the games by name, and by what announces them. There should be one for each name."""
    games: dict[str, dict[str, EntryPoint]] = {}
    for point in entry_points(group=GROUP):
        games.setdefault(point.name, {})[point.value] = point
    return games


def game_names() -> list[str]:
    """Return the names of the installed games, in alphabetical order."""
    return sorted(_announced())


def find_game(text: str) -> GameClass:
    """Find a game.

    Args:
        text: The name of an installed game, or a file and a class, such as `mygame.py:MyGame`.

    Returns:
        The class of the game.

    Raises:
        Problem: If there is no such game, or it cannot be loaded.
    """
    # On Windows, a path may hold a colon of its own.
    file, colon, name = text.rpartition(":")
    if colon and file.endswith(".py"):
        return _from_file(Path(file), name)
    if text.endswith(".py"):
        message = f"name the class of the game as well, such as {text}:MyGame"
        raise Problem(message)
    announced = _announced()
    if text not in announced:
        known = ", ".join(sorted(announced)) or "none"
        message = (
            f"there is no game called {text!r}. Installed games: {known}. "
            "A game in a file is named like mygame.py:MyGame"
        )
        raise Problem(message)
    point, *others = announced[text].values()
    if others:
        values = ", ".join(sorted(announced[text]))
        message = f"several packages have a game called {text!r}: {values}"
        raise Problem(message)
    module = _import(point.module, text)
    return _class_in(module, point.attr, text)


def _from_file(file: Path, name: str) -> GameClass:
    if not file.is_file():
        message = f"there is no file {file}"
        raise Problem(message)
    folder = str(file.resolve().parent)
    # The game may import other files next to it. The game checker finds it there again. The folder
    # comes last, so that a file such as random.py in it does not hide Python's own module from us.
    if folder not in sys.path:
        sys.path.append(folder)
    if not file.stem.isidentifier():
        message = f"Python cannot import {file.name}. Rename it, such as to mygame.py"
        raise Problem(message)
    module = _import(file.stem, str(file))
    found = module.__file__
    if found is None or not Path(found).samefile(file):
        message = f"Python has another module called {file.stem}. Rename {file}"
        raise Problem(message)
    return _class_in(module, name, str(file))


def _import(module: str, shown: str) -> ModuleType:
    try:
        return import_module(module)
    except (Exception, SystemExit) as error:
        # Leave out the lines of this file and of Python's own import.
        hidden = (f'"{__file__}"', "importlib")
        lines = traceback.format_exception(error, chain=False)
        report = "".join(line for line in lines if not any(part in line for part in hidden))
        message = f"{shown} cannot be loaded.\n{printable(report.rstrip())}"
        raise Problem(message) from error


def _class_in(module: ModuleType, name: str, shown: str) -> GameClass:
    found = cast("object", getattr(module, name, None))
    if _is_game(found):
        return cast("GameClass", found)
    classes = [
        key
        for key, value in cast("dict[str, object]", vars(module)).items()
        if _is_game(value) and cast("type", value).__module__ == module.__name__
    ]
    message = f"{shown} has no game called {name!r}. Its games: {', '.join(classes) or 'none'}"
    raise Problem(message)


def _is_game(value: object) -> bool:
    return isinstance(value, type) and issubclass(value, Environment) and value is not Environment
