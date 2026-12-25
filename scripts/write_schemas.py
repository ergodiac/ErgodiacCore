"""Write the JSON Schema files in `protocol/schemas/` from the Python types.

With `--check`, change nothing and fail if the files are out of date.
"""

import argparse
import json
import sys
from pathlib import Path

from ergodiac.core.schemas import documents
from repo_files import ROOT

FOLDER = ROOT / "protocol" / "schemas"


def expected() -> dict[str, str]:
    """Build the text of every file.

    Returns:
        The text by file name.
    """
    return {
        name: json.dumps(document, indent=2, ensure_ascii=False) + "\n"
        for name, document in documents().items()
    }


def problems(folder: Path, wanted: dict[str, str]) -> list[str]:
    """Compare a folder with the files that it should hold.

    Args:
        folder: The folder. It may be missing.
        wanted: The text by file name.

    Returns:
        One message for each file that differs, is missing or should not be there.
    """
    present = {path.name for path in folder.iterdir()} if folder.is_dir() else set[str]()
    messages = [f"{name}: should not be there" for name in present - wanted.keys()]
    for name, text in wanted.items():
        if name not in present:
            messages.append(f"{name}: missing")
        elif (folder / name).read_text(encoding="utf-8") != text:
            messages.append(f"{name}: out of date")
    return sorted(messages)


def write(folder: Path, wanted: dict[str, str]) -> None:
    """Make a folder hold exactly the given JSON files.

    Args:
        folder: The folder. It is created if it is missing.
        wanted: The text by file name.
    """
    folder.mkdir(parents=True, exist_ok=True)
    for path in folder.glob("*.json"):
        if path.name not in wanted:
            path.unlink()
    for name, text in wanted.items():
        (folder / name).write_text(text, encoding="utf-8", newline="\n")


def main() -> int:
    """Write or check the files.

    Returns:
        1 if a file is wrong, otherwise 0.
    """
    parser = argparse.ArgumentParser(description="Write the JSON Schema files.")
    parser.add_argument("--check", action="store_true", help="only compare, and change nothing")
    wanted = expected()
    if not parser.parse_args().check:
        write(FOLDER, wanted)
    messages = problems(FOLDER, wanted)
    for message in messages:
        print(f"protocol/schemas/{message}")
    if messages:
        print("To update the files, run: uv run scripts/write_schemas.py")
    else:
        print(f"{len(wanted)} schema files are up to date")
    return int(bool(messages))


if __name__ == "__main__":
    sys.exit(main())
