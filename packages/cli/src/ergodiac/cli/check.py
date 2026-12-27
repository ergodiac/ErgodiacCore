"""`ergodiac check`: test a game for the mistakes that are easy to make."""

import argparse
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path
from typing import TYPE_CHECKING, cast

from ergodiac.cli.find import find_game, find_player, printable, traceback_of
from ergodiac.cli.problem import Problem

if TYPE_CHECKING:
    from ergodiac.core.models import JsonObject
    from ergodiac.engine.check import Report, Steps

__all__ = ["add_arguments", "run"]


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments of `ergodiac check`."""
    parser.epilog = "The exit status is 0 if the game passed, and 1 if it did not."
    _ = parser.add_argument("game", help="a name, or a place such as mygame.py:MyGame")
    _ = parser.add_argument(
        "--set",
        action="append",
        default=[],
        metavar="NAME=VALUE",
        dest="settings",
        help="change a setting of the game, such as --set stones=5. Can be repeated",
    )
    _ = parser.add_argument(
        "--examples",
        type=Path,
        metavar="FILE",
        help="a JSON file with a list of actions, for a game with rules made by `allow_any`",
    )
    _ = parser.add_argument(
        "--player",
        metavar="PLACE",
        help="a function that makes sensible moves, such as mygame.py:sensible",
    )
    _ = parser.add_argument(
        "--matches",
        type=int,
        default=100,
        metavar="N",
        help="how many matches each check plays, at most (%(default)s)",
    )
    _ = parser.add_argument(
        "--seed", type=int, default=0, metavar="N", help="another number gives other matches"
    )
    _ = parser.add_argument(
        "--seconds",
        type=float,
        metavar="N",
        help="how long each check may take. The default is about 10. Raise --matches as well",
    )
    _ = parser.add_argument(
        "--json",
        action="store_true",
        help="print the report as JSON. This format is not stable yet, and may change",
    )


def run(options: argparse.Namespace) -> int:
    """Run `ergodiac check`."""
    try:
        # Hypothesis is optional, and `ergodiac check --help` must work without it.
        from ergodiac.engine.check import PlayerError, check_game  # noqa: PLC0415  # reason: an optional extra
    except ImportError as error:
        if error.name != "hypothesis":
            raise
        raise Problem(str(error)) from error  # It says how to install it.

    settings = _settings(cast("list[str]", options.settings))
    examples = _examples(cast("Path | None", options.examples))
    # What a game prints must not end up in the report.
    with redirect_stdout(sys.stderr):
        game = find_game(cast("str", options.game))
        place = cast("str | None", options.player)
        player = None if place is None else find_player(place)
        try:
            report = check_game(
                game,
                settings,
                examples=examples,
                player=player,
                matches=cast("int", options.matches),
                seed=cast("int", options.seed),
                seconds=cast("float | None", options.seconds),
            )
        except PlayerError as error:
            cause = error.__cause__
            shown = "" if cause is None else f"\n{traceback_of(cause).rstrip()}"
            raise Problem(printable(f"{error}{shown}")) from error
        except ValueError as error:
            raise Problem(printable(str(error))) from error
    if cast("bool", options.json):
        print(json.dumps(_plain(report), indent=2))
    else:
        print(printable(str(report), whole=True))
    return 0 if report.passed else 1


def _settings(given: list[str]) -> "JsonObject":
    settings: JsonObject = {}
    for text in given:
        name, equals, value = text.partition("=")
        if not name or not equals:
            message = f"--set needs a name and a value, such as stones=5, not {printable(text)!r}"
            raise Problem(message)
        try:
            settings[name] = json.loads(value)
        except ValueError:
            settings[name] = value  # Text needs no quotes, which are hard to type in some shells.
    return settings


def _examples(file: Path | None) -> "list[JsonObject]":
    if file is None:
        return []
    shown = printable(str(file))
    try:
        # Some editors on Windows put a mark at the start of the file.
        found = cast("object", json.loads(file.read_text(encoding="utf-8-sig")))
    except OSError as error:
        message = f"{shown} cannot be read: {error.strerror or error}"
        raise Problem(message) from error
    except (ValueError, RecursionError) as error:
        message = f"{shown} is not JSON: {printable(str(error))}"
        raise Problem(message) from error
    if not isinstance(found, list) or not all(
        isinstance(item, dict) for item in cast("list[object]", found)
    ):
        message = f'{shown} needs a list of actions, such as [{{"kind": "bid", "price": 3}}]'
        raise Problem(message)
    return cast("list[JsonObject]", found)


def _plain(report: "Report") -> "JsonObject":
    return {
        "stable": False,
        "game": report.game,
        "rules_version": report.rules_version,
        "passed": report.passed,
        "findings": [
            {
                "code": finding.code,
                "message": finding.message,
                "steps": None if finding.steps is None else _repeat(finding.steps),
            }
            for finding in report.findings
        ],
        "counted": dict(report.counted),
        "not_tested": dict(report.not_tested),
        "slowest_ms": report.slowest_ms,
        "largest_bytes": report.largest_bytes,
        # Like the line of the printed report, it is there only with --player or --seconds.
        **({"phases": dict(report.phases)} if report.phases else {}),
    }


def _repeat(steps: "Steps") -> "JsonObject":
    return {
        "players": steps.players,
        "seed": steps.seed,
        "replies": [[reply.model_dump(mode="json") for reply in each] for each in steps.replies],
        "note": steps.note,
    }
