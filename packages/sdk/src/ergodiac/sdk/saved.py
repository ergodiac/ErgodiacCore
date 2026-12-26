"""The saved messages of a match, with which a person can run a bot again."""

import json
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Final

__all__ = ["load", "messages"]

messages: Final[list[bytes]] = []
"""The lines to play, or nothing if they come from the standard input."""


def load(file: Path) -> None:
    """Read the messages, so that `run` plays them.

    Args:
        file: What `run_match` saved for the author, such as `bot0.jsonl`.

    Raises:
        SystemExit: If the file cannot be used.
    """
    try:
        lines = file.read_bytes().splitlines()
    except OSError as error:
        sys.exit(f"{file} cannot be read: {error.strerror}")
    if not _is_hello(lines[:1]):
        sys.exit(f"{file} does not hold the messages that a bot was sent in a match.")
    messages[:] = lines


def _is_hello(lines: Iterable[bytes]) -> bool:
    try:
        return [json.loads(line)["type"] for line in lines] == ["hello"]
    except (ValueError, TypeError, LookupError):
        return False
