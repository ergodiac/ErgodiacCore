"""`ergodiac games`: list the installed games, or explain one."""

import argparse
import inspect
import json
import sys
from typing import TYPE_CHECKING, cast

from ergodiac.cli.find import find_game, game_names, printable
from ergodiac.cli.problem import Problem
from ergodiac.core.boundary import Description, GameError
from ergodiac.core.env.game import GameClass
from ergodiac.core.local import connect
from ergodiac.core.messages import Act, encode
from ergodiac.core.seeds import MasterSeed

if TYPE_CHECKING:
    from ergodiac.core.models import JsonObject

__all__ = ["add_arguments", "run"]

# The example of a request is always the same one.
_SEED = MasterSeed("00" * 32)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments of `ergodiac games`."""
    _ = parser.add_argument(
        "game", nargs="?", help="explain this game: a name, or a place such as mygame.py:MyGame"
    )


def run(options: argparse.Namespace) -> int:
    """Run `ergodiac games`."""
    name = cast("str | None", options.game)
    return _list() if name is None else _explain(name)


def _rules(game: GameClass) -> str:
    """Return the text in which the author explains the game."""
    module = sys.modules.get(game.__module__)
    # `inspect.getdoc` would find the text of the library for a game that has none.
    for text in (None if module is None else module.__doc__, game.__doc__):
        if text is not None and text.strip():
            return printable(inspect.cleandoc(text), whole=True)
    return "It has no explanation."


def _players(about: Description) -> str:
    fewest, most = about.min_players, about.max_players
    return f"{fewest} players" if fewest == most else f"{fewest} to {most} players"


def _list() -> int:
    names = game_names()
    if not names:
        print("No games are installed.")
    width = max(map(len, names), default=0)
    status = 0
    for name in names:
        try:
            game = find_game(name)
            text = f"{_players(connect(game).description)}. {_rules(game).splitlines()[0]}"
        except (Problem, GameError, ValueError) as error:
            text, status = f"does not work: {printable(str(error))}", 1
        print(f"{name:{width}}  {text}")
    print("\nThe rules of one: ergodiac games NAME")
    return status


def _explain(name: str) -> int:
    game = find_game(name)
    try:
        host = connect(game)
        about = host.description
        position = host.start(about.min_players, _SEED.game_seed())
    except (GameError, ValueError) as error:
        message = f"the game {name} does not work: {printable(str(error))}"
        raise Problem(message) from error
    print(f"{about.name}, rules version {about.rules_version}, {_players(about)}\n")
    print(_rules(game))
    if about.config:
        print("\nSettings, and their usual values:")
        fields = cast("dict[str, JsonObject]", about.config_schema.get("properties", {}))
        for setting, value in about.config.items():
            text = fields.get(setting, {}).get("description", "")
            print(printable(f"  {setting} = {json.dumps(value)}  {text}".rstrip(), whole=True))
    if not about.higher_score_wins:
        print("\nThe lowest score wins.")
    if position.requests:
        request = position.requests[0]
        # Written and read again, it looks just as a bot gets it.
        act = Act(
            id=1,
            step=0,
            phase=request.phase,
            observation=request.observation,
            legal=request.legal,
            time_ms=0,
            bank_ms=0,
        )
        sent = cast("JsonObject", json.loads(encode(act)))
        print("\nWhat a bot is asked, for example at the start:")
        print(f"  request.observation = {_json(sent['observation'])}")
        print(f"  request.legal = {_json(sent['legal'])}")
        if request.default is not None:
            print(f"\nAn answer: {_json(request.default)}")
    return 0


def _json(value: object) -> str:
    return printable(json.dumps(value, ensure_ascii=False), whole=True)
