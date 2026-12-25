"""Fail when the number of tests falls.

The floor is the larger of two numbers: the count in `specs/test_count_baseline.json`, and the
count at the commit where this branch left `main`. To remove tests on purpose, set the baseline to
the new count in the same pull request. The branch's own baseline is then the only floor, and
because the file is protected, the maintainer sees the change.

Tests are counted from the source, so a parametrised test counts once. Fewer parameters is a change
that only a reviewer can catch.
"""

import argparse
import ast
import json
import re
import sys
from collections.abc import Iterable, Mapping

from repo_files import ROOT, files, git, merge_base

BASELINE = "specs/test_count_baseline.json"
RUST_TEST = re.compile(r"^\s*#\[(?:\w+::)*test\]", re.MULTILINE)


def count_python(source: str) -> int:
    """Count the test functions and methods in a Python file.

    Args:
        source: The text of the file.

    Returns:
        The number of functions whose names start with `test`.
    """
    functions = (ast.FunctionDef, ast.AsyncFunctionDef)
    nodes = ast.walk(ast.parse(source))
    return sum(isinstance(node, functions) and node.name.startswith("test") for node in nodes)


def count(sources: Iterable[tuple[str, str]]) -> dict[str, int]:
    """Count the tests in a set of files.

    Args:
        sources: Pairs of repository path and text.

    Returns:
        The number of tests by language.
    """
    totals = {"python": 0, "rust": 0}
    for name, source in sources:
        if name.endswith(".rs"):
            totals["rust"] += len(RUST_TEST.findall(source))
        elif name.startswith("tests/") and name.rpartition("/")[2].startswith("test_"):
            totals["python"] += count_python(source)
    return totals


def shortfalls(
    now: Mapping[str, int],
    baseline: Mapping[str, int],
    before: Mapping[str, int] | None,
) -> list[str]:
    """Compare the current count with its floor.

    Args:
        now: The current count by language.
        baseline: The count in the baseline file.
        before: The count where the branch started, or None to use the baseline only.

    Returns:
        One message for each language whose count is too low.
    """
    messages: list[str] = []
    for language, total in now.items():
        floor = max(baseline[language], before[language] if before else 0)
        if total < floor:
            messages.append(f"{language}: {total} tests, but there were at least {floor}")
    return messages


def _count_at(commit: str) -> dict[str, int]:
    names = git("ls-tree", "-r", "-z", "--name-only", commit).split("\0")
    wanted = (name for name in names if name.endswith((".py", ".rs")))
    return count((name, git("show", f"{commit}:{name}")) for name in wanted)


def main() -> int:
    """Compare the working tree with the baseline and the base branch.

    Returns:
        1 if there are fewer tests than allowed, otherwise 0.
    """
    parser = argparse.ArgumentParser(description="Fail when the number of tests falls.")
    parser.add_argument("--base", default="origin/main", help="the branch to compare with")
    base: str = parser.parse_args().base

    now = count(
        (path.relative_to(ROOT).as_posix(), path.read_text(encoding="utf-8"))
        for path in files(".py", ".rs")
    )
    baseline: dict[str, int] = json.loads((ROOT / BASELINE).read_text(encoding="utf-8"))
    commit = merge_base(base)
    if commit is None:
        print(f"note: {base} not found, so only the baseline file was compared")
    baseline_changed = commit and git("diff", "--name-only", commit, "--", BASELINE)
    before = _count_at(commit) if commit and not baseline_changed else None

    messages = shortfalls(now, baseline, before)
    for message in messages:
        print(message)
    if messages:
        print(f"If tests were removed on purpose, update {BASELINE} and say why.")
    else:
        print(", ".join(f"{total} {language} tests" for language, total in now.items()))
    return int(bool(messages))


if __name__ == "__main__":
    sys.exit(main())
