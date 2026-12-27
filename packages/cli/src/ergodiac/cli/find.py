"""Finds a game by its name, or by the place of its file."""

import importlib
import sys
import traceback
from importlib.metadata import EntryPoint, entry_points
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, cast

from ergodiac.cli.files import is_file
from ergodiac.cli.problem import Problem
from ergodiac.core.env import Environment
from ergodiac.core.env.game import GameClass
from ergodiac.viewers.text import clean

if TYPE_CHECKING:
    from ergodiac.engine.check import Player

__all__ = ["GROUP", "find_game", "find_player", "game_names", "printable", "traceback_of"]

GROUP = "ergodiac.games"
"""The group of entry points in which a package announces its games."""

_LONG = 300
"""How many characters of a line are shown."""


def printable(text: str, *, whole: bool = False) -> str:
    """Make text from a stranger safe to print on a terminal. Its lines stay.

    Args:
        text: Any text.
        whole: Whether to keep long lines, which are otherwise cut.
    """
    return "\n".join(_line(line, whole=whole) for line in text.replace("\r\n", "\n").split("\n"))


def _line(line: str, *, whole: bool) -> str:
    if whole or len(line) <= _LONG:
        return clean(line.expandtabs())
    return f"{clean(line[:_LONG].expandtabs())}... ({len(line)} characters)"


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


def find_player(text: str) -> "Player":
    """Find a function that makes moves for the game checker.

    Args:
        text: A file or a module, and a function, such as `mygame.py:sensible`.

    Returns:
        The function.

    Raises:
        Problem: If there is no such function, or it cannot be loaded.
    """
    place, colon, name = text.rpartition(":")
    if not colon or not place or not name:
        message = f"--player needs a file and a function, such as mygame.py:sensible, not {text!r}"
        raise Problem(message)
    module = _module_of(Path(place)) if place.endswith(".py") else _import(place, place)
    found = cast("object", getattr(module, name, None))
    if not callable(found):
        message = f"{place} has no function called {name!r}"
        raise Problem(message)
    return cast("Player", found)


def _from_file(file: Path, name: str) -> GameClass:
    return _class_in(_module_of(file), name, str(file))


def _module_of(file: Path) -> ModuleType:
    if not is_file(file):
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
    return module


def _import(module: str, shown: str) -> ModuleType:
    try:
        return importlib.import_module(module)
    except (Exception, SystemExit) as error:
        message = f"{shown} cannot be loaded.\n{printable(traceback_of(error).rstrip())}"
        raise Problem(message) from error


def traceback_of(error: BaseException) -> str:
    """Write an error and its causes, without the lines of this file and of Python's own import."""
    found = traceback.TracebackException.from_exception(error)
    left = [found]
    while left:
        one = left.pop()
        kept = [frame for frame in one.stack if not _imports(frame.filename)]
        one.stack = traceback.StackSummary.from_list(kept)
        left.extend(other for other in (one.__cause__, one.__context__) if other is not None)
    return "".join(found.format())


def _imports(file: str) -> bool:
    return file in {__file__, importlib.__file__} or file.startswith("<frozen importlib")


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
