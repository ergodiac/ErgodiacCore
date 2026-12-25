"""Fail when code switches off a check without giving a written reason.

Python: put the reason on the same line, for example
`# noqa: S311  # reason: seeded generator for test data`.
Rust: use the built-in form, `#[allow(lint, reason = "...")]`, and write `// SAFETY:` above
`unsafe`.
"""

import ast
import io
import re
import sys
import tokenize
from collections.abc import Iterator
from pathlib import Path

from repo_files import ROOT, files

type Finding = tuple[int, str]

SUPPRESSION = re.compile(
    r"#\s*(noqa|type:\s*ignore|pyright:|basedpyright:|ruff:|flake8:|fmt:\s*(off|skip))",
    re.IGNORECASE,
)
MIN_REASON = 10
REASON = re.compile(rf"#\s*reason:\s*\S.{{{MIN_REASON - 1},}}")
SKIPS = {"skip", "skipif", "xfail", "importorskip"}
RUST_ATTRIBUTE = re.compile(r"#!?\[[^\]]*?\b(allow|expect|ignore)\b[^\]]*\]", re.DOTALL)
RUST_REASON = re.compile(rf'(reason|ignore)\s*=\s*"[^"]{{{MIN_REASON},}}"')
RUST_NOISE = re.compile(
    r"""//[^\n]*|/\*.*?\*/|r(#*)".*?"\1|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])'""", re.DOTALL
)


def _call_name(node: ast.expr) -> str:
    target = node.func if isinstance(node, ast.Call) else node
    return target.attr if isinstance(target, ast.Attribute) else ""


def _has_reason(node: ast.expr) -> bool:
    if not isinstance(node, ast.Call):
        return False
    given = [word.value for word in node.keywords if word.arg == "reason"]
    if _call_name(node) == "skip":
        given += node.args[:1]
    return any(
        not (isinstance(value, ast.Constant) and len(str(value.value).strip()) < MIN_REASON)
        for value in given
    )


def python_findings(source: str) -> Iterator[Finding]:
    """Find suppressions and skipped tests without a reason in Python source.

    Args:
        source: The text of a Python file.

    Yields:
        The line number and a description of each one.
    """
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if (
            token.type == tokenize.COMMENT
            and SUPPRESSION.search(token.string)
            and not REASON.search(token.string)
        ):
            yield token.start[0], f"suppression without `# reason: ...`: {token.string}"

    tree = ast.parse(source)
    called = {id(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg == "suppress_health_check":
            line = source.splitlines()[node.value.lineno - 1]
            if not REASON.search(line):
                yield node.value.lineno, "suppress_health_check without `# reason: ...`"
        if (
            isinstance(node, ast.Call | ast.Attribute)
            and id(node) not in called
            and _call_name(node) in SKIPS
            and "pytest" in ast.unparse(node)
            and not _has_reason(node)
        ):
            yield node.lineno, f"{ast.unparse(node)} without a reason"


def _blank(match: re.Match[str]) -> str:
    return re.sub(r"[^\n]", " ", match.group())


def rust_findings(source: str) -> Iterator[Finding]:
    """Find suppressions, ignored tests and `unsafe` without a reason in Rust source.

    Args:
        source: The text of a Rust file.

    Yields:
        The line number and a description of each one.
    """
    code = RUST_NOISE.sub(_blank, source)
    lines = source.splitlines()
    for match in RUST_ATTRIBUTE.finditer(code):
        original = source[match.start() : match.end()]
        if not RUST_REASON.search(original):
            yield code.count("\n", 0, match.start()) + 1, f"{original} without a reason"
    for number, line in enumerate(code.splitlines(), start=1):
        if not re.search(r"\bunsafe\b", line):
            continue
        above = number - 2
        while (
            above >= 0 and lines[above].lstrip().startswith("//") and "SAFETY:" not in lines[above]
        ):
            above -= 1
        if above < 0 or "// SAFETY:" not in lines[above]:
            yield number, "unsafe without a `// SAFETY:` comment above it"


def findings(path: Path) -> list[Finding]:
    """Check one file.

    Args:
        path: A Python or Rust file.

    Returns:
        The findings, in line order.
    """
    source = path.read_text(encoding="utf-8")
    find = rust_findings if path.suffix == ".rs" else python_findings
    return sorted(find(source))


def main() -> int:
    """Check every Python and Rust file in the repository.

    Returns:
        1 if there are findings, otherwise 0.
    """
    failed = False
    for path in files(".py", ".pyi", ".rs"):
        for line, message in findings(path):
            failed = True
            print(f"{path.relative_to(ROOT).as_posix()}:{line}: {message}")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
