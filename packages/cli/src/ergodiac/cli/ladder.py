"""`ergodiac ladder`: let the bots of a folder play again and again, and rank them."""

import argparse
import json
import re
import sqlite3
import sys
import time
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path
from typing import cast
from uuid import uuid4

from ergodiac.cli.find import find_game, printable
from ergodiac.cli.ladder_folder import LadderFolder
from ergodiac.cli.ladder_game import BotGoneError, Task, play_apart
from ergodiac.cli.problem import Problem
from ergodiac.cli.stopping import bot_launcher
from ergodiac.core.boundary import Description, GameError
from ergodiac.core.local import connect
from ergodiac.engine import MatchRequest
from ergodiac.engine.ladder import (
    GameResult,
    Ladder,
    LadderError,
    LadderStore,
    Line,
    NextGame,
    Player,
    points,
)
from ergodiac.engine.supervisor import Fence

__all__ = ["add_arguments", "run"]

_OPEN = (
    "Note: the bots run as ordinary programs here, and can read your files. "
    "For bots that you do not trust, write ranked = true into ladder.toml."
)
_BARE = (
    "Note: the ladder has no folder packages, so the bots have only what comes with Python, "
    "and not ergodiac.sdk. See how to make the folder at "
    "https://github.com/ergodiac/ErgodiacCore/blob/main/docs/running-a-ladder.md"
)
_FENCE_SECONDS = 30 * 60
_BOT_WAIT_SECONDS = 60


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments of `ergodiac ladder`."""
    parser.epilog = (
        "The folder has a file ladder.toml with the settings, and a folder bots with a folder for "
        "each bot. Stop the ladder with Ctrl+C at any time. The same command goes on."
    )
    _ = parser.add_argument("folder", type=Path, help="the folder of the ladder")
    _ = parser.add_argument(
        "--rounds", type=_count, metavar="N", help="stop after N rounds. The usual is to go on"
    )
    _ = parser.add_argument(
        "--show", action="store_true", help="show the leaderboard, and play nothing"
    )
    _ = parser.add_argument("--json", action="store_true", help="with --show: print JSON")
    _ = parser.add_argument("--resume", metavar="BOT", help="let a paused bot play again")


def _count(text: str) -> int:
    if not re.fullmatch(r"0*[1-9][0-9]{0,5}", text):
        message = "it must be a whole number from 1 to 999999"
        raise argparse.ArgumentTypeError(message)
    return int(text)


def run(options: argparse.Namespace) -> int:
    """Run `ergodiac ladder`."""
    folder = LadderFolder(cast("Path", options.folder))
    settings = folder.settings
    about = _describe(folder)
    try:
        with LadderStore(folder.database, about.name, settings.players) as store:
            ladder = Ladder(store, settings.rules)
            if (name := cast("str | None", options.resume)) is not None:
                _resume(ladder, name)
            elif cast("bool", options.show):
                _show(ladder, as_json=cast("bool", options.json))
            else:
                # Any signal to stop ends the process of the game first, and with it the bots.
                with bot_launcher():
                    _play(ladder, folder, about, cast("int | None", options.rounds))
    except (LadderError, sqlite3.Error) as error:
        message = f"{folder.database}: {error}"
        raise Problem(message) from error
    return 0


def _describe(folder: LadderFolder) -> Description:
    settings = folder.settings
    game = find_game(settings.game)
    try:
        about = connect(game, settings.config).description
    except (GameError, ValueError) as error:
        message = f"the game {settings.game} does not work: {printable(str(error))}"
        raise Problem(message) from error
    if not about.min_players <= settings.players <= about.max_players:
        message = (
            f"{about.name} is for {about.min_players} to {about.max_players} players, "
            f"not {settings.players}"
        )
        raise Problem(message)
    return about


def _resume(ladder: Ladder, name: str) -> None:
    try:
        ladder.resume(name)
    except KeyError as error:
        message = f"there is no bot {name!r} in this ladder"
        raise Problem(message) from error
    print(f"{printable(name)} plays again")


def _fence_holds() -> bool:
    if sys.platform == "linux":
        # FenceError is an OSError. Let the game report any reason for refusal.
        with suppress(OSError):
            return not Fence().problems
    return False


def _show_play_notice(folder: LadderFolder) -> None:
    if not folder.settings.ranked:
        print(_OPEN, file=sys.stderr, flush=True)
    elif folder.packages is None:
        print(_BARE, file=sys.stderr, flush=True)


def _plan(
    ladder: Ladder,
    folder: LadderFolder,
    end: int | None,
    sitting_out: set[str],
    *,
    starting: bool,
    deadline: float | None,
) -> tuple[NextGame | None, float | None]:
    players = folder.settings.players
    unavailable: set[str] = set()
    while True:
        if not starting:
            for news in folder.refresh(
                ladder.store, starting=False, omit=sitting_out, unavailable=unavailable
            ):
                print(printable(news))
        if ladder.open_game() is None and ladder.store.last_round() == end:
            return None, None
        if planned := ladder.next():
            return planned, deadline
        if starting or not folder.can_wait(ladder.store, unavailable):
            break
        if deadline is None:
            print(
                f"Waiting for {players} bots of different authors that are ready to play.",
                flush=True,
            )
            deadline = time.monotonic() + _BOT_WAIT_SECONDS
        left = deadline - time.monotonic()
        if left <= 0:
            break
        time.sleep(min(1, left))
        sitting_out.clear()
    message = f"a table needs {players} bots of different authors that are ready to play"
    raise Problem(message)


def _play(ladder: Ladder, folder: LadderFolder, about: Description, rounds: int | None) -> None:
    """Play until the user stops it, or until so many rounds are over."""
    _show_play_notice(folder)
    broken = 0
    changed: set[str] = set()
    sitting_out: set[str] = set()
    fence_until: float | None = None
    deadline: float | None = None
    starting = True
    try:
        for news in folder.refresh(ladder.store):
            print(printable(news))
        end = None if rounds is None else ladder.store.last_round() + rounds
        if end is not None and ladder.open_game() is not None:
            end -= 1  # Count the interrupted round after checking which bots are back.
        while True:
            planned, deadline = _plan(
                ladder, folder, end, sitting_out, starting=starting, deadline=deadline
            )
            if planned is None:
                break
            starting = False
            if folder.settings.ranked and (fence_until is None or time.monotonic() >= fence_until):
                fence_until = time.monotonic() + _FENCE_SECONDS if _fence_holds() else None
            try:
                game = _play_one(
                    planned, folder, about, ladder.store, fence_holds=fence_until is not None
                )
            except BotGoneError as error:
                # Try a returned bot once. If it changes again, give the others a turn.
                sitting_out.update(changed & error.bots)
                changed.update(error.bots)
                _show_bot_changes(folder, error)
                continue
            if game.result.status != "completed":
                fence_until = None
            paused = ladder.add(game)
            deadline = None
            changed.clear()
            sitting_out.clear()
            print(_line(game))
            for name in paused:
                print(f"{printable(name)} is paused, as it often does not start")
            _ = cast("object", sys.stdout.flush())
            broken = broken + 1 if game.host_failed else 0
            if broken > ladder.rules.repeats:
                message = f"the computer failed {broken} times in a row: {_why(game)}"
                raise Problem(message)
    finally:
        _show(ladder, as_json=False)


def _show_bot_changes(folder: LadderFolder, error: BotGoneError) -> None:
    if error.reason is not None:
        for name in sorted(error.bots):
            if notice := folder.sit_out(name, error.reason):
                print(printable(notice))


def _play_one(
    planned: NextGame,
    folder: LadderFolder,
    about: Description,
    store: LadderStore,
    *,
    fence_holds: bool,
) -> GameResult:
    settings = folder.settings
    match_id = str(uuid4())
    place = folder.path / "games" / f"{planned.block:06}-{planned.game}-{match_id[:8]}"
    place.mkdir(parents=True)
    request = MatchRequest(
        bots=tuple(folder.bot(name) for name in planned.seats),
        clock=settings.clock,
        ranked=settings.ranked,
        packages=folder.packages,
        match_id=match_id,
        parallel_matches=1,
    )
    task = Task(
        game=settings.game,
        config=settings.config,
        request=request,
        folder=place,
        fence_holds=fence_holds,
    )
    replay, result = play_apart(task, settings.seconds)
    versions = {entry.name: entry.version for entry in store.entries()}
    header = None if replay is None else replay.header
    if header is not None:
        # What was really played, if somebody changed a file in the meantime.
        versions |= {bot.name: bot.version_hash for bot in header.players}
    return GameResult(
        match_id=match_id,
        round=planned.round,
        block=planned.block,
        game=planned.game,
        players=tuple(Player(entry=name, version=versions[name]) for name in planned.seats),
        rules_version=about.rules_version,
        higher_score_wins=about.higher_score_wins,
        result=result,
        header=header,
    )


def _why(game: GameResult) -> str:
    return printable(" ".join(game.result.notes)) or "no reason was given"


def _line(game: GameResult) -> str:
    """Say in one line how a game ended."""
    where = f"round {game.round}, table {game.block}, game {game.game + 1}"
    names = [printable(player.entry) for player in game.players]
    if game.result.outcome is None:
        blamed = ", ".join(names[seat] for seat in game.failed_starts)
        return f"{where}: no result. {f'Did not start: {blamed}' if blamed else _why(game)}"
    gained = points(game)
    order = sorted(gained, key=lambda seat: -gained[seat])
    return f"{where}: {', '.join(f'{names[seat]} {gained[seat]:g}' for seat in order)}"


def _show(ladder: Ladder, *, as_json: bool) -> None:
    """Print the leaderboard."""
    lines = ladder.leaderboard()
    if as_json:
        print(json.dumps({"format": "ergodiac.ladder", "format_version": 0, "lines": _data(lines)}))
        return
    if not lines:
        print("There are no results yet")
        return
    width = max(3, *(len(printable(line.entry.name)) for line in lines))
    print(f"\nplace  {'bot':{width}}  points  range        games")
    for line in lines:
        rating = line.rating
        marks = [
            "" if line.best == line.worst else f"could be {line.best} to {line.worst}",
            "provisional" if line.provisional else "",
            "paused" if line.entry.paused else "",
        ]
        name = f"{printable(line.entry.name):{width}}"
        numbers = f"{rating.value:6.3f}  {rating.low:.2f} - {rating.high:.2f}  {line.games:5}"
        print(f"{line.place:5}  {name}  {numbers}  {', '.join(filter(None, marks))}".rstrip())


def _data(lines: Sequence[Line]) -> list[dict[str, object]]:
    return [
        {
            "place": line.place,
            "best": line.best,
            "worst": line.worst,
            "bot": line.entry.name,
            "author": line.entry.author,
            "version": line.entry.version,
            "points": line.rating.value,
            "low": line.rating.low,
            "high": line.rating.high,
            "games": line.games,
            "games_of_this_version": line.current,
            "provisional": line.provisional,
            "paused": line.entry.paused,
        }
        for line in lines
    ]
