"""Runs a bot again from saved messages: `python -m ergodiac.sdk bot.py bot0.jsonl`."""

import runpy
import sys
from pathlib import Path

from ergodiac.sdk.saved import load

_NEEDED = 3


def main() -> None:
    """Start the bot as Python would. What follows the two files is for the bot itself.

    Raises:
        SystemExit: If a file is missing or cannot be used.
    """
    if len(sys.argv) < _NEEDED:
        sys.exit("usage: python -m ergodiac.sdk bot.py bot0.jsonl [the bot's own arguments]")
    bot, file, *others = sys.argv[1:]
    if not Path(bot).is_file():
        sys.exit(f"{bot} is not a file")
    load(Path(file))
    sys.argv = [bot, *others]
    # The bot can import the files next to it, as in a match.
    sys.path[0] = str(Path(bot).resolve().parent)
    _ = runpy.run_path(bot, run_name="__main__")


main()
