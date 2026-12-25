"""The ergodiac command."""

import argparse
from collections.abc import Sequence
from importlib.metadata import version

__all__ = ["__version__", "main"]

__version__ = version("ergodiac")


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line.

    Args:
        argv: The arguments after the command name. Defaults to those of the process.

    Returns:
        The exit status for the process.
    """
    parser = argparse.ArgumentParser(
        prog="ergodiac",
        description="Run bot competitions for student societies.",
    )
    _ = parser.add_argument("--version", action="version", version=f"ergodiac {__version__}")
    _ = parser.parse_args(argv)
    print(f"ergodiac {__version__}")
    return 0
