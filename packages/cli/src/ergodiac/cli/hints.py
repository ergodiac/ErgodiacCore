"""Reads in a bot's log why it failed, and what its author can do."""

import re
from pathlib import Path

__all__ = ["hint", "own_lines", "split_reports", "start_error"]

# How the SDK starts a report about the bot's own code.
_FAILED = re.compile(r"Your code failed in (.+)\.\n")
_TRACEBACK = "Traceback (most recent call last):"
# Either the SDK or Python, when the time is up, writes one of these.
_REPORT = re.compile(r"Your code failed in .+\.$|Timeout \(\d+:\d+:[\d.]+\)!$", re.MULTILINE)
_INSIDE = re.compile(rf"(?<=[^\n])(?={_REPORT.pattern})", re.MULTILINE)
_SDK_LINE = re.compile(r'\s*File ".*ergodiac[/\\]sdk[/\\]\w+\.py", line ')
_RELATIVE = re.compile(r"^ +from \.(\w*) import (.+)$", re.MULTILINE)
_MISSING = re.compile(r"No module named '(\w+)")


def start_error(log: str) -> str:
    """Find the error for which a bot did not start, as `start() failed: TypeError: ...`."""
    reports = list(_FAILED.finditer(log))
    if not reports:
        return "its code failed at the start"
    lines = log[reports[-1].end() :].splitlines()
    while _TRACEBACK in lines:
        lines = lines[lines.index(_TRACEBACK) + 1 :]
    error = next((line for line in lines if line and not line.startswith(" ")), "unknown error")
    return f"{reports[-1][1]} failed: {error}"


def split_reports(log: str) -> str:
    """Let every report start its line. The bot may have printed the start of that line."""
    return _INSIDE.sub("\n", log)


def own_lines(log: str) -> tuple[list[str], list[int]]:
    """Leave out what is about the SDK.

    Returns:
        The other lines, and the numbers of those that start a report.
    """
    lines: list[str] = []
    ours = False
    for line in log.splitlines():
        # The code of a line comes below it, further to the right.
        ours = _SDK_LINE.match(line) is not None or (ours and line.startswith("    "))
        if not ours:
            lines.append(line)
    return lines, [number for number, line in enumerate(lines) if _REPORT.match(line)]


def hint(log: str, file: Path | None) -> str | None:
    """Say what the author can do about an import that failed.

    Args:
        log: What the bot wrote.
        file: The user's file, if only that file was copied and not its folder.
    """
    if "attempted relative import" in log:
        found = _RELATIVE.search(log)
        module, names = ("", "helper") if found is None else found.groups()
        right = f"from {module} import {names}" if module else f"import {names}"
        return f"Write {right} instead of from .{module} import {names}"
    if file is None:
        return None
    for name in map(str, _MISSING.findall(log)):
        for beside in (f"{name}.py", name):
            if (file.parent / beside).exists():
                return (
                    f"Only {file.name} was copied for the match, without {beside}. Put both into a "
                    f"folder, call {file.name} bot.py there, and name the folder in the command"
                )
    return None
