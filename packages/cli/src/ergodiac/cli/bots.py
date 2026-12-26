"""Where a bot's files are, and which names they must not have."""

import re
import sys
from pathlib import Path

from ergodiac.cli.problem import Problem

__all__ = ["bot_source", "check_file", "check_files", "check_name"]

_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,49}")
_DEVICE = re.compile(r"con|prn|aux|nul|(com|lpt)[0-9]")
# A file with such a name in the folder of a bot hides the module that the bot needs.
_MODULES = sys.stdlib_module_names | {"ergodiac"}

_SOURCE = '''\
"""{name}, a bot{purpose}."""

from ergodiac.sdk import Bot, run


class MyBot(Bot):
    def act(self, request):
        # request.observation is what your bot sees, and request.legal is what it may do.
        # An answer looks like request.default. What you print() goes to the bot's log.
        return request.random_action()


if __name__ == "__main__":
    run(MyBot)
'''


def bot_source(name: str, game: str | None = None) -> str:
    """Write a bot that plays random legal moves.

    Args:
        name: The bot's name.
        game: The game that it is for, if that is known.

    Returns:
        The content of its `bot.py`.
    """
    return _SOURCE.format(name=name, purpose="" if game is None else f" for {game}")


def check_name(name: str) -> None:
    """Check the name of a new bot.

    Args:
        name: The name of its folder.

    Raises:
        Problem: If it would not work everywhere.
    """
    small = name.lower()
    if name in {"", ".", ".."}:
        problem = "give the name of a new folder, such as mybot"
    elif not _NAME.fullmatch(name):
        problem = "use up to 50 letters, digits, _ and -, and start with a letter"
    elif small in {module.lower() for module in _MODULES}:
        problem = "it is the name of a Python module, which the bot could then not use"
    elif _DEVICE.fullmatch(small):
        problem = "Windows does not allow it"
    elif small == "matches":
        problem = "the folder with your matches has this name"
    else:
        return
    message = f"a bot cannot be called {name!r}: {problem}"
    raise Problem(message)


def check_files(folder: Path) -> None:
    """Check that no file in the folder of a bot hides a module of Python.

    A bot that imports `random` would get `random.py` from its own folder. So would the libraries
    that it uses, and the message would point at them and not at the file.

    Args:
        folder: The bot's folder.

    Raises:
        Problem: If there is such a file.
    """
    for file in sorted([*folder.glob("*.py"), *folder.glob("*/__init__.py")]):
        check_file(file)


def check_file(file: Path) -> None:
    """Check that a file does not hide a module of Python. See `check_files`.

    Args:
        file: The file, or the `__init__.py` of a package.

    Raises:
        Problem: If it does.
    """
    name = file.parent.name if file.name == "__init__.py" else file.stem
    if name in _MODULES:
        message = (
            f"{file} hides Python's own module {name}, so the bot would not work. "
            f"Rename it, such as to my_{name}"
        )
        raise Problem(message)
