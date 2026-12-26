"""Writes commands that the user can copy into a terminal."""

import re
import shlex
import sys

__all__ = ["command"]

_PLAIN = re.compile(r"[\w@%+=:./-]+" if sys.platform != "win32" else r"[\w@+=:./\\-]+")
# Between double quotes, these still mean something in some shell.
_SPECIAL = re.compile(r'["$`\\!]')


def command(*arguments: str) -> str:
    """Return a call of `ergodiac` as one has to type it."""
    return " ".join(["ergodiac", *map(_quoted, arguments)])


def _quoted(argument: str) -> str:
    if _PLAIN.fullmatch(argument):
        return argument
    # Double quotes work in every shell, but not for every character.
    if sys.platform == "win32" or not _SPECIAL.search(argument):
        return f'"{argument}"'
    return shlex.quote(argument)
