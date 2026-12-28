"""The ergodiac command."""

import argparse
import errno
import io
import os
import sys
from collections.abc import Sequence
from importlib import import_module
from importlib.metadata import version
from typing import Protocol, cast

from ergodiac.cli.problem import Problem, Stopped

__all__ = ["__version__", "main"]

__version__ = version("ergodiac")

# Every subcommand is the module of the same name in this folder, and has the two functions of
# `Command`. Only the one that is used is imported, so that `ergodiac --help` stays fast.
_COMMANDS = {
    "games": "list the installed games, or explain one",
    "new": "create a bot that already plays",
    "match": "play a match between bots",
    "ladder": "let many bots play again and again, and rank them",
    "replay": "show a replay step by step",
    "check": "test a game for the mistakes that are easy to make",
}

_INTERRUPTED = 130
# What the system says if nobody reads the output any more, as with `| head`, or if the terminal
# was closed.
_NO_READER = {errno.EPIPE, errno.EINVAL if sys.platform == "win32" else errno.EIO}


class Command(Protocol):
    """What the module of a subcommand must have."""

    def add_arguments(self, parser: argparse.ArgumentParser) -> None:
        """Add the arguments of the subcommand to its parser."""
        ...

    def run(self, options: argparse.Namespace) -> int:
        """Run the subcommand.

        Args:
            options: The arguments that `add_arguments` described.

        Returns:
            The exit status for the process.

        Raises:
            Problem: If the user must correct something. `main` prints it, and exits with status 2.
        """
        ...


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line.

    Args:
        argv: The arguments after the command name. Defaults to those of the process.

    Returns:
        The exit status for the process.
    """
    arguments = sys.argv[1:] if argv is None else list(argv)
    try:
        try:
            return _run(arguments)
        finally:  # Python would do it later, when an error can no longer be handled.
            _ = cast("object", sys.stdout.flush())
    except Stopped as stopped:
        return stopped.status
    except KeyboardInterrupt:
        return _INTERRUPTED
    except OSError as error:
        file = cast("object", error.filename)
        if file is None and error.errno in _NO_READER:
            # Python writes what is left when it stops, which would fail again.
            _ = os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
            return 0
        what = "" if file is None else f"{file}: "
        print(f"ergodiac: {what}{error.strerror or error}", file=sys.stderr)
        return 2


def _run(arguments: list[str]) -> int:
    for stream in (sys.stdout, sys.stderr):
        # An old Windows terminal cannot show every character. That must not stop the command.
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(
        prog="ergodiac",
        description="Run bot competitions for student societies.",
    )
    _ = parser.add_argument("--version", action="version", version=f"ergodiac {__version__}")
    subparsers = parser.add_subparsers(title="commands", metavar="COMMAND", dest="command")
    commands: dict[str, Command] = {}
    for name, summary in _COMMANDS.items():
        subparser = subparsers.add_parser(
            name, help=summary, description=f"{summary.capitalize()}."
        )
        if name in arguments:
            commands[name] = cast("Command", cast("object", import_module(f"ergodiac.cli.{name}")))
            commands[name].add_arguments(subparser)
    options = parser.parse_args(arguments)
    chosen = cast("str | None", options.command)
    if chosen is None:
        print(f"ergodiac {__version__}")
        print("Try: ergodiac --help", file=sys.stderr)
        return 0
    try:
        return commands[chosen].run(options)
    except Problem as problem:
        print(f"ergodiac {chosen}: {problem}", file=sys.stderr)
        return 2
