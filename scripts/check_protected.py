"""Fail when a pull request changes a protected path without the `spec-change` label.

`specs/PROTECTED` lists the paths. The list is read from both the base branch and the pull request,
so removing a line does not unprotect that path until the removal itself has been accepted.

This is a tripwire. It makes a change to a check or a specification visible; it cannot stop someone
who is allowed to add the label.
"""

import argparse
import os
import subprocess
import sys
from collections.abc import Iterable

from repo_files import ROOT, git

LABEL = "spec-change"
LIST = "specs/PROTECTED"


def parse(text: str) -> list[str]:
    """Read a list of protected paths.

    Args:
        text: One path on each line. A trailing `/` means a whole folder, and `#` starts a comment.

    Returns:
        The paths.
    """
    lines = (line.partition("#")[0].strip() for line in text.splitlines())
    return [line for line in lines if line]


def protected(changed: Iterable[str], entries: Iterable[str]) -> list[str]:
    """Pick out the protected files.

    Args:
        changed: Repository paths of changed files.
        entries: Protected paths, as `parse` returns them.

    Returns:
        The changed files that are protected, sorted.
    """
    listed = tuple(entries)
    return sorted(
        name
        for name in changed
        if any(
            name == entry or (entry.endswith("/") and name.startswith(entry)) for entry in listed
        )
    )


def _list_at(revision: str) -> list[str]:
    try:
        return parse(git("show", f"{revision}:{LIST}"))
    except subprocess.CalledProcessError:
        return []


def main() -> int:
    """Compare a branch with its base. The labels come from the variable `PR_LABELS`.

    Returns:
        1 if a protected path changed without the label, otherwise 0.
    """
    parser = argparse.ArgumentParser(description="Check for changes to protected paths.")
    parser.add_argument("--base", default="origin/main")
    base: str = parser.parse_args().base

    entries = {*parse((ROOT / LIST).read_text(encoding="utf-8")), *_list_at(base)}
    # Without rename detection, a file moved out of a protected folder still counts as changed.
    changed = git("diff", "--name-only", "--no-renames", "-z", f"{base}...HEAD").split("\0")
    touched = protected(changed, entries)
    labelled = LABEL in os.environ.get("PR_LABELS", "").split(",")
    for name in touched:
        print(name)
    if not touched:
        print("No protected path changed.")
    elif labelled:
        print(f"Protected paths changed, and the `{LABEL}` label is present.")
    else:
        print(
            f"Protected paths changed. The maintainer must read them and add the `{LABEL}` label."
        )
    return int(bool(touched) and not labelled)


if __name__ == "__main__":
    sys.exit(main())
