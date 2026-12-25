"""Run basedpyright once for each `pyrightconfig.json`.

Packages use different modes and Python versions, and one run cannot mix them.
"""

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from repo_files import ROOT, files


def check(config: Path) -> tuple[Path, int, str]:
    """Type-check one project.

    Args:
        config: The project's `pyrightconfig.json`.

    Returns:
        The configuration, the exit status and the output.
    """
    command = ["basedpyright", "--warnings", "--project", str(config)]
    result = subprocess.run(  # noqa: S603  # reason: a fixed program and a tracked path, with no shell
        command, cwd=ROOT, check=False, capture_output=True, text=True, encoding="utf-8"
    )
    return config, result.returncode, result.stdout + result.stderr


def main() -> int:
    """Type-check every project, a few at a time.

    Returns:
        1 if any project has an error or a warning, otherwise 0.
    """
    configs = files("pyrightconfig.json")
    failed = False
    with ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as pool:
        for config, status, output in pool.map(check, configs):
            project = config.parent.relative_to(ROOT).as_posix()
            print(f"{project}: {'ok' if status == 0 else 'failed'}")
            if status != 0:
                failed = True
                print(output)
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
