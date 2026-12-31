"""Looks at a place that the user named."""

from pathlib import Path
from stat import S_ISDIR, S_ISREG

__all__ = ["is_directory", "is_file"]


def is_directory(path: Path) -> bool:
    """Check for a directory and let access errors reach the caller."""
    try:
        return S_ISDIR(path.stat().st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return False


def is_file(path: Path) -> bool:
    """Say whether there is a file at this place.

    `Path.is_file` differs between versions of Python if a folder cannot be opened. It fails, or
    says that there is nothing.

    Raises:
        OSError: If this cannot be found out. `main` prints it.
    """
    try:
        return S_ISREG(path.stat().st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return False
