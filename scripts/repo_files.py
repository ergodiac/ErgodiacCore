"""Shared helpers for the repository checks: paths, tracked files and Git."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run(*command: str) -> str:
    """Run a command in the repository root and return its output.

    Args:
        command: The program and its arguments. No shell is involved.

    Returns:
        Standard output, unchanged.
    """
    result = subprocess.run(  # noqa: S603  # reason: no shell, and callers pass fixed programs
        command, cwd=ROOT, check=True, stdout=subprocess.PIPE, text=True, encoding="utf-8"
    )
    return result.stdout


def git(*args: str) -> str:
    """Run a Git command in the repository and return its output.

    Args:
        args: The arguments after `git`.

    Returns:
        Standard output, unchanged.
    """
    return run("git", *args)


def files(*suffixes: str) -> list[Path]:
    """List files that are tracked, or new and not ignored, by suffix.

    Args:
        suffixes: Endings to keep, such as `.py`.

    Returns:
        Absolute paths, sorted, without files deleted from the working tree.
    """
    names = git("ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")
    paths = (ROOT / name for name in sorted(set(names)) if name.endswith(suffixes))
    return [path for path in paths if path.is_file()]


def merge_base(base: str) -> str | None:
    """Find the commit where the current branch left another one.

    Args:
        base: A revision, such as `origin/main`.

    Returns:
        The commit hash, or None if the revision or a common ancestor is missing.
    """
    try:
        return git("merge-base", base, "HEAD").strip()
    except subprocess.CalledProcessError:
        return None
