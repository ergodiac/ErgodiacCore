"""The packages that an event offers to its bots, besides what comes with Python.

The rules are in `specs/supervisor/README.md`.
"""

import hashlib
import os
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from importlib.machinery import all_suffixes
from pathlib import Path
from typing import final

from ergodiac.core.models import JsonObject

__all__ = ["Packages", "read_packages"]

# Python imports the last two by itself at every start.
_TAKEN = sys.stdlib_module_names | {"sitecustomize", "usercustomize"}
# Programs, which name the place of the Python that installed them.
_PROGRAMS = frozenset({"bin", "Scripts"})
_ABOUT = ".dist-info"


@final
@dataclass(frozen=True, slots=True)
class Packages:
    """The packages that every bot of a match may import.

    Attributes:
        folder: Where they are, as a full path without links.
        names: What was installed, such as `numpy==2.5.5`.
        hash: A hash of their files, by the rule in `specs/supervisor/README.md`.
    """

    folder: Path
    names: tuple[str, ...]
    hash: str

    @property
    def report(self) -> JsonObject:
        """What the replay says about them. It does not say where they are."""
        return {"names": list(self.names), "hash": self.hash}


def _module(entry: os.DirEntry[str]) -> str | None:
    """Return the name under which Python would import something in the folder."""
    if entry.is_dir():
        return entry.name
    for suffix in sorted(all_suffixes(), key=len, reverse=True):
        if entry.name.endswith(suffix):
            return entry.name.removesuffix(suffix)
    return None


def _is_counted(name: str, *, top: bool) -> bool:
    """Say whether something counts for the hash. The rest differs from one computer to another."""
    if name == "__pycache__":
        return False
    return not (top and (name in _PROGRAMS or name.startswith(".") or name.endswith(_ABOUT)))


def _files(folder: Path) -> Iterator[tuple[str, Path]]:
    """Find the files that count, and refuse what no bot should be shown."""
    left = [(folder, "", True)]
    while left:
        place, before, counted = left.pop()
        with os.scandir(place) as entries:
            for entry in entries:
                name = before + entry.name
                counts = counted and _is_counted(entry.name, top=not before)
                try:
                    _ = name.encode()
                except UnicodeEncodeError:
                    message = f"the name {name!a} among the packages is not UTF-8"
                    raise ValueError(message) from None
                if entry.is_dir(follow_symlinks=False) and not entry.is_junction():
                    left.append((Path(entry.path), f"{name}/", counts))
                elif not entry.is_file(follow_symlinks=False):
                    # A link would lead nowhere behind the fence. Through a pipe or a socket, bots
                    # could leave messages, although they cannot change a file.
                    message = f"{name!a} among the packages is not an ordinary file or folder"
                    raise ValueError(message)
                elif counts:
                    yield name, Path(entry.path)


def read_packages(folder: Path) -> Packages:
    """Check a folder of installed packages, and note what is in it.

    Args:
        folder: The folder, as `uv pip install --target` makes it.

    Returns:
        The packages.

    Raises:
        ValueError: If the folder cannot be offered to bots, with the reason.
        OSError: If it cannot be read.
    """
    folder = folder.resolve(strict=True)
    if os.pathsep in str(folder):
        # Python reads its import path as a list with this character between the parts.
        message = f"the path of the packages must not hold {os.pathsep!r}: {str(folder)!a}"
        raise ValueError(message)
    names: list[str] = []
    with os.scandir(folder) as entries:
        for entry in entries:
            if (module := _module(entry)) in _TAKEN:
                message = f"{entry.name!a} among the packages would replace Python's own {module}"
                raise ValueError(message)
            if entry.name.endswith(_ABOUT):
                names.append("==".join(entry.name.removesuffix(_ABOUT).rsplit("-", 1)))
    text = hashlib.sha256()
    for name, path in sorted(_files(folder), key=lambda item: item[0].encode()):
        with path.open("rb") as file:
            digest = hashlib.file_digest(file, "sha256").hexdigest()
        text.update(f"{name}\0{digest}\n".encode())
    return Packages(folder=folder, names=tuple(sorted(names)), hash=text.hexdigest())
