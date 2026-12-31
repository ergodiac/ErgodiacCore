"""The files of a bot, and the hash that tells one version of it from another.

The rules are in `specs/replay/README.md`.
"""

import hashlib
import json
import os
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath

__all__ = ["BotFilesError", "bot_files", "bot_hash", "bot_hash_of_digests"]

_LEFT_OUT = frozenset({"__pycache__", "matches"})


class BotFilesError(ValueError):
    """The files of a bot cannot be used. The bot's author can correct them."""


def _is_left_out(name: str, *, folder: bool) -> bool:
    return name.startswith(".") or (folder and name in _LEFT_OUT)


def _is_path_left_out(parts: Sequence[str]) -> bool:
    last = len(parts) - 1
    return any(
        name != ".." and _is_left_out(name, folder=index < last) for index, name in enumerate(parts)
    )


def bot_files(folder: Path) -> dict[str, Path]:
    """Find the files that belong to a bot.

    What tools leave behind is left out: names that start with `.`, such as a virtual environment,
    and folders called `__pycache__` or `matches`.

    Args:
        folder: The bot's folder.

    Returns:
        The files, by their path from the folder with `/` between the parts, in the order of the
        bytes of that path.

    Raises:
        BotFilesError: If the folder holds something that is neither a file nor a folder, such as a
            symbolic link, or a name that is not UTF-8.
        OSError: If the folder cannot be read.
    """
    found: dict[str, Path] = {}
    left = [(folder, "")]
    while left:
        place, before = left.pop()
        with os.scandir(place) as entries:
            for entry in entries:
                is_folder = entry.is_dir(follow_symlinks=False)
                if _is_left_out(entry.name, folder=is_folder):
                    continue
                name = before + entry.name
                try:
                    _ = name.encode()
                except UnicodeEncodeError:
                    message = f"the name {name!a} is not UTF-8"
                    raise BotFilesError(message) from None
                if is_folder and not entry.is_junction():
                    left.append((Path(entry.path), f"{name}/"))
                elif entry.is_file(follow_symlinks=False):
                    found[name] = Path(entry.path)
                else:
                    # A removed entry is a missing file, not an unsupported file type.
                    _ = entry.stat(follow_symlinks=False)
                    message = f"{name!a} is not an ordinary file or folder. Use a copy, not a link"
                    raise BotFilesError(message)
    return dict(sorted(found.items(), key=lambda item: item[0].encode()))


def bot_hash(command: Sequence[str], files: dict[str, Path]) -> str:
    """Calculate the hash of one version of a bot.

    Args:
        command: The command that starts the bot. A path inside its folder is relative to it.
        files: The bot's files, from `bot_files`.

    Returns:
        The hash, as 64 lower-case hexadecimal digits.

    Raises:
        BotFilesError: If the command names a file that was left out.
        OSError: If a file cannot be read.
    """
    digests: dict[str, str] = {}
    for name, path in files.items():
        with path.open("rb") as file:
            digests[name] = hashlib.file_digest(file, "sha256").hexdigest()
    return _hash(command, digests)


def bot_hash_of_digests(command: Sequence[str], digests: Mapping[str, str]) -> str:
    """Calculate the hash of a bot whose files are not in a folder, such as those of an archive.

    It is the hash that `bot_hash` gives once the files are in a folder.

    Args:
        command: The command that starts the bot. A path inside its folder is relative to it.
        digests: The SHA-256 of each file as 64 lower-case hexadecimal digits, by its path from the
            folder with `/` between the parts. What `bot_files` leaves out may be here, and does
            not count.

    Returns:
        The hash, as 64 lower-case hexadecimal digits.

    Raises:
        BotFilesError: If the command names a file that was left out, or a path is not one of a
            file inside the folder.
    """
    counted: dict[str, str] = {}
    for name, digest in digests.items():
        parts = name.split("/")
        if not {"", ".", ".."}.isdisjoint(parts) or "\0" in name:
            message = f"{name!a} is not the path of a file inside the bot's folder"
            raise BotFilesError(message)
        if not _is_path_left_out(parts):
            counted[name] = digest
    try:
        ordered = sorted(counted.items(), key=lambda item: item[0].encode())
    except UnicodeEncodeError as error:
        message = f"the name {error.object!a} is not UTF-8"
        raise BotFilesError(message) from None
    return _hash(command, dict(ordered))


def _hash(command: Sequence[str], digests: Mapping[str, str]) -> str:
    """Hash the command and the files, which are in the right order already."""
    for part in command:
        parts = PurePosixPath(part.replace("\\", "/")).parts
        # A program of the system, such as /home/me/.venv/bin/python, is not one of the bot's files.
        inside = bool(parts) and not (parts[0] == "/" or parts[0].endswith(":"))
        if inside and part not in digests and _is_path_left_out(parts):
            message = f"the command uses {part!a}, which is not counted as one of the bot's files"
            raise BotFilesError(message)
    text = hashlib.sha256(json.dumps(list(command), separators=(",", ":")).encode() + b"\n")
    for name, digest in digests.items():
        text.update(f"{name}\0{digest}\n".encode())
    return text.hexdigest()
