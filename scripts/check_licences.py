"""Check the licences of Python dependencies.

Runtime dependencies need a licence on the allow list. Development tools may also use the reviewed
exceptions, because they are never shipped. `cargo deny` does the same job for Rust (deny.toml).
"""

import re
import sys
from collections.abc import Collection
from importlib.metadata import PackageNotFoundError, metadata

from repo_files import run

ALLOWED = frozenset(
    {
        "0BSD",
        "Apache-2.0",
        "BSD-2-Clause",
        "BSD-3-Clause",
        "ISC",
        "MIT",
        "PSF-2.0",
        "Python-2.0",
        "Unicode-3.0",
        "Zlib",
    }
)
# Weak copyleft on unmodified tools that are not shipped. Reviewed when M0 was built.
DEVELOPMENT_ONLY = frozenset({"MPL-2.0"})
# Older packages describe their licence in free text or in classifiers.
SPDX = {
    "3-Clause BSD License": "BSD-3-Clause",
    "Apache 2.0": "Apache-2.0",
    "Apache License 2.0": "Apache-2.0",
    "Apache Software License": "Apache-2.0",
    "BSD 2-Clause License": "BSD-2-Clause",
    "BSD-3-Clause License": "BSD-3-Clause",
    "ISC License (ISCL)": "ISC",
    "MIT License": "MIT",
    "Mozilla Public License 2.0 (MPL 2.0)": "MPL-2.0",
    "Python Software Foundation License": "PSF-2.0",
}


def is_allowed(expression: str, allowed: Collection[str]) -> bool:
    """Evaluate an SPDX licence expression.

    Args:
        expression: For example `MIT OR (Apache-2.0 AND BSD-3-Clause)`.
        allowed: The accepted licence identifiers.

    Returns:
        Whether the expression can be satisfied with accepted licences only. An expression that
        cannot be read is not accepted.
    """
    tokens = re.findall(r"[()]|[^\s()]+", expression)
    position = 0

    def peek() -> str:
        return tokens[position] if position < len(tokens) else ""

    def take() -> str:
        nonlocal position
        word = peek()
        position += 1
        return word

    def term() -> bool:
        word = take()
        if word == "(":
            value = either()
            return take() == ")" and value
        return word in allowed

    def both() -> bool:
        value = term()
        while peek() == "AND":
            _ = take()
            value = term() and value
        return value

    def either() -> bool:
        value = both()
        while peek() == "OR":
            _ = take()
            value = both() or value
        return value

    result = either()
    return result and position == len(tokens)


def licence_of(package: str) -> str:
    """Look up the licence that an installed package declares.

    Args:
        package: The distribution name.

    Returns:
        An SPDX expression where possible, otherwise the text the package gives, or `unknown`.
    """
    fields = metadata(package)
    if expression := fields.get("License-Expression"):
        return expression
    declared: list[str] = fields.get_all("Classifier", failobj=[])
    classifiers = [
        SPDX.get(name, name)
        for value in declared
        if value.startswith("License :: ")
        # "BSD License" does not say which one, so the License field decides.
        and (name := value.rpartition(" :: ")[2]) not in {"OSI Approved", "BSD License"}
    ]
    if classifiers:
        return " AND ".join(classifiers)
    text = (fields.get("License") or "unknown").strip().partition("\n")[0]
    return SPDX.get(text, text)


def dependencies(*options: str) -> set[str]:
    """List the third-party packages in the lock file.

    Args:
        options: Extra options for `uv export`, such as `--no-dev`.

    Returns:
        The distribution names.
    """
    exported = run(
        *("uv", "export", "--quiet", "--frozen", "--all-packages", "--no-emit-workspace"),
        *("--no-hashes", "--no-annotate", "--no-header", *options),
    )
    return {line.partition("==")[0].strip() for line in exported.splitlines() if "==" in line}


def main() -> int:
    """Check every dependency that is installed on this platform.

    Returns:
        1 if a licence is not accepted, otherwise 0.
    """
    runtime = dependencies("--no-dev")
    failed = False
    checked = 0
    for package in sorted(dependencies()):
        try:
            licence = licence_of(package)
        except PackageNotFoundError:
            print(f"note: {package} is not installed on this platform, so it was not checked")
            continue
        checked += 1
        allowed = ALLOWED if package in runtime else ALLOWED | DEVELOPMENT_ONLY
        if not is_allowed(licence, allowed):
            failed = True
            kind = "runtime" if package in runtime else "development"
            print(f"{package} ({kind}): licence not accepted: {licence}")
    print(f"licences: checked {checked} packages, {len(runtime)} of them needed at run time")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
