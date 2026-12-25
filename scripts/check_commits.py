"""Check the commits on this branch: message format, or sign-off.

Pull requests are merged by rebase, so every commit reaches `main` as it is. Each one is checked.
"""

import argparse
import re
import sys
from typing import NamedTuple

from repo_files import git

TYPES = ("build", "chore", "ci", "docs", "feat", "fix", "perf", "refactor", "revert", "test")
SUBJECT = re.compile(rf"(?:{'|'.join(TYPES)})(?:\([a-z0-9][a-z0-9-]*\))?!?: \S.*")
MAX_SUBJECT = 72
SIGN_OFF = re.compile(r"^Signed-off-by: .+ <(?P<email>[^<>\s]+)>$", re.MULTILINE)


class Commit(NamedTuple):
    """The parts of a commit that are checked."""

    sha: str
    email: str
    message: str


def message_problem(commit: Commit) -> str | None:
    """Check a message against Conventional Commits.

    Args:
        commit: The commit to check.

    Returns:
        What is wrong, or None.
    """
    subject, _, rest = commit.message.partition("\n")
    if not SUBJECT.fullmatch(subject):
        return f"the first line must be `type(scope): summary`, with a type from {', '.join(TYPES)}"
    if len(subject) > MAX_SUBJECT:
        return f"the first line has {len(subject)} characters, and the limit is {MAX_SUBJECT}"
    if rest and not rest.startswith("\n"):
        return "the second line must be empty"
    return None


def sign_off_problem(commit: Commit) -> str | None:
    """Check that the author signed off the commit.

    Args:
        commit: The commit to check.

    Returns:
        What is wrong, or None.
    """
    emails = {match["email"].casefold() for match in SIGN_OFF.finditer(commit.message)}
    if not emails:
        return "no `Signed-off-by:` line"
    if commit.email.casefold() not in emails:
        return "no `Signed-off-by:` line with the author's email address"
    return None


def commits(base: str, head: str) -> list[Commit]:
    """List the commits that are on one revision and not on another.

    Args:
        base: The revision the branch is compared with.
        head: The tip of the branch.

    Returns:
        The commits, oldest first, without merge commits.
    """
    log = git("log", "--reverse", "--no-merges", "--format=%H%x00%ae%x00%B%x01", f"{base}..{head}")
    entries = (entry.strip("\n") for entry in log.split("\x01"))
    return [Commit(*entry.split("\0", 2)) for entry in entries if entry]


def main() -> int:
    """Check every commit in a range.

    Returns:
        1 if any commit has a problem, otherwise 0.
    """
    parser = argparse.ArgumentParser(description="Check the commits on this branch.")
    parser.add_argument("check", choices=("message", "sign-off"))
    parser.add_argument("--base", default="origin/main")
    parser.add_argument("--head", default="HEAD")
    options = parser.parse_args()
    check: str = options.check
    base: str = options.base
    head: str = options.head

    find_problem = message_problem if check == "message" else sign_off_problem
    found = commits(base, head)
    problems = [(commit, problem) for commit in found if (problem := find_problem(commit))]
    for commit, problem in problems:
        subject = commit.message.partition("\n")[0]
        print(f"{commit.sha[:10]} {subject}\n    {problem}")
    if problems and check == "sign-off":
        print("To certify your own commits: git rebase --signoff origin/main (see CONTRIBUTING.md)")
    print(f"{check}: checked {len(found)} commits, {len(problems)} with problems")
    return int(bool(problems))


if __name__ == "__main__":
    sys.exit(main())
