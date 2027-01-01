"""The call for organisers: play one match between the bots in some folders."""

import logging
import os
import shutil
import sys
from contextlib import ExitStack, nullcontext
from errno import EEXIST
from functools import cache
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory, gettempdir
from typing import Annotated, Literal, cast
from uuid import uuid4

from pydantic import Field

from ergodiac.core.bots import bot_files, bot_hash
from ergodiac.core.boundary import Host
from ergodiac.core.clock import Clock
from ergodiac.core.models import Hash, InputModel
from ergodiac.core.seeds import MasterSeed
from ergodiac.engine._bot_reads import bot_reader
from ergodiac.engine.match import BotVersion, MatchReport, MatchSettings, play_match
from ergodiac.engine.supervisor import (
    BotProgram,
    Fence,
    JobLauncher,
    Launcher,
    Limits,
    Packages,
    PlainLauncher,
    make_supervisor,
    read_packages,
)

__all__ = ["BotEntry", "MatchRequest", "best_launcher", "run_match"]

_log = logging.getLogger(__name__)


class BotEntry(InputModel):
    """A bot that takes part.

    Attributes:
        name: Its name, for the replay.
        folder: The folder with its files.
        command: How to start it, from inside its folder. The name `python` means the Python that
            runs the match.
    """

    name: Annotated[str, Field(min_length=1, max_length=200)]
    folder: Path
    command: Annotated[tuple[str, ...], Field(min_length=1)] = ("python", "bot.py")


class MatchRequest(InputModel):
    """Everything about a match, besides the game and the seed. It can be stored and shown.

    Attributes:
        bots: The bots, in seat order.
        clock: The time limits. The usual ones are 10 s to start and 1 s for each move.
        ranked: Whether the match counts for a ranking. It is then refused unless every protection
            holds, and each bot sees only the files that count towards its version.
        memory_mb: The most memory for each bot, in units of 1,048,576 bytes, or None for no limit.
        processes: The most processes and threads for each bot, or None for no limit.
        packages: A folder of installed packages that every bot may import, or None for only what
            comes with Python. The replay names them.
        observation: `recent` sends the game's events to the bots, and `complete` sends none.
        failures: The counted failure that makes a player forfeit.
        missed_in_a_row: So many requests in a row without an answer in time are a forfeit.
        match_id: The match's identifier. The usual value is a new one.
        game_version: The version of the game's code.
        package_hash: A hash of the game's code, if you have one.
        parallel_matches: How many matches run at once on this machine, if you know.
    """

    bots: Annotated[tuple[BotEntry, ...], Field(min_length=1)]
    clock: Clock = Clock(handshake_ms=10_000, per_move_ms=1_000, bank_ms=0)
    ranked: bool = False
    memory_mb: Annotated[int, Field(ge=16)] | None = 512
    processes: Annotated[int, Field(ge=1)] | None = 32
    packages: Path | None = None
    observation: Literal["recent", "complete"] = "recent"
    failures: Annotated[int, Field(ge=1)] = 3
    missed_in_a_row: Annotated[int, Field(ge=1)] = 10
    match_id: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    game_version: Annotated[str, Field(min_length=1, max_length=200)] = "0"
    package_hash: Hash | None = None
    parallel_matches: Annotated[int, Field(ge=1)] | None = None


@cache
def best_launcher() -> Launcher:
    """Find the best protection that this computer offers. It is tried out once in each run.

    Returns:
        The fence on Linux if it can be used, and otherwise what the system has.
    """
    if sys.platform == "win32":
        launcher: Launcher = JobLauncher()
    else:
        launcher = PlainLauncher()
        if sys.platform == "linux":
            try:
                fence = Fence()
            except OSError as error:
                _log.warning("There is no fence for bots on this computer: %s", error)
            else:
                if fence.protections.files_hidden:
                    launcher = fence
                for name, reason in fence.problems.items():
                    _log.warning("A protection does not hold here: %s. %s", name, reason)
    if not launcher.protections.files_hidden:
        _log.warning("Bots can read your files and the seed of the match. Only run bots you trust.")
    return launcher


def _copy(bot: BotEntry, target: Path) -> Path:
    """Copy only the files that count towards the version of a bot."""
    read = bot_reader.get()
    with read(bot.name):
        files = bot_files(bot.folder)
    for name, source in files.items():
        place = target / PurePosixPath(name)
        place.parent.mkdir(parents=True, exist_ok=True)
        try:
            _ = shutil.copy(source, place)
        except OSError as error:
            # A failure to write the private copy is a host error. It can name both files.
            names = cast("tuple[object, object]", (error.filename, error.filename2))
            if names in {(source, None), (str(source), None)}:
                with read(bot.name):
                    raise
            raise
    return target


def _version(bot: BotEntry, folder: Path, *, ranked: bool) -> BotVersion:
    with bot_reader.get()(bot.name) if not ranked else nullcontext():
        return BotVersion(name=bot.name, version_hash=bot_hash(bot.command, bot_files(folder)))


def _packages(folder: Path, *others: Path) -> Packages:
    """Check the folder of packages. Every bot can read all of it."""
    whole = folder.resolve()
    for other in (Path.home(), Path(gettempdir()), *others):
        if other.resolve().is_relative_to(whole):
            message = f"the folder of packages must not hold {other}, because bots can read it"
            raise ValueError(message)
    return read_packages(folder)


def _check_free(folder: Path, bots: int) -> None:
    """Refuse a folder that is missing or holds the files of another match."""
    present = {file.name for file in folder.iterdir()}
    for name in (f"bot{seat}.{kind}" for seat in range(bots) for kind in ("jsonl", "log")):
        if name in present:
            raise FileExistsError(EEXIST, os.strerror(EEXIST), str(folder / name))


def run_match(
    request: MatchRequest,
    game: Host,
    replay: Path,
    *,
    seed: MasterSeed | None = None,
    launcher: Launcher | None = None,
    author_files: Path | None = None,
) -> MatchReport:
    """Play one match, and write its replay.

    Args:
        request: The bots and the settings.
        game: The game with its settings, from `ergodiac.core.local.connect`. It is used up.
        replay: The file to write. It must not exist yet. It holds the seed, so it is for the
            organiser until the match is over.
        seed: The master seed. The usual value is a new secret one.
        launcher: How the bots are started. The usual value is `best_launcher()`.
        author_files: A folder for what the author of a bot may want to see: `bot0.jsonl`
            with all that was sent to the first bot, and `bot0.log` with its standard error. Give
            each author only their own. Files of an earlier match are never replaced.

    Returns:
        The result. A match that is void has no scores. Its notes say why.

    Raises:
        ValueError: If the settings do not fit the game, the files of a bot or the packages cannot
            be used, or a ranked match lacks a protection.
        OSError: If a file cannot be read or written.
    """
    if author_files is not None:
        _check_free(author_files, len(request.bots))
    launcher = launcher or best_launcher()
    with ExitStack() as after:
        folders = [bot.folder.absolute() for bot in request.bots]
        packages = None
        if request.packages is not None:
            private = [replay] if author_files is None else [replay, author_files]
            packages = _packages(request.packages, *folders, *private)
        if request.ranked:
            copies = after.enter_context(TemporaryDirectory(prefix="ergodiac-bots-"))
            folders = [
                _copy(bot, Path(copies) / str(seat)) for seat, bot in enumerate(request.bots)
            ]
        settings = MatchSettings(
            match_id=request.match_id or str(uuid4()),
            game_version=request.game_version,
            package_hash=request.package_hash,
            bots=tuple(
                _version(bot, folder, ranked=request.ranked)
                for bot, folder in zip(request.bots, folders, strict=True)
            ),
            clock=request.clock,
            observation=request.observation,
            failures=request.failures,
            missed_in_a_row=request.missed_in_a_row,
            ranked=request.ranked,
            parallel_matches=request.parallel_matches,
        )
        memory = None if request.memory_mb is None else request.memory_mb << 20
        supervisor = make_supervisor(
            [
                BotProgram(bot.command, folder)
                for bot, folder in zip(request.bots, folders, strict=True)
            ],
            launcher,
            Limits(memory_bytes=memory, processes=request.processes),
            copies=author_files,
            packages=packages,
        )
        file = after.enter_context(replay.open("xb"))
        try:
            report = play_match(settings, game, supervisor, file, seed=seed)
        except ValueError:
            file.close()
            if not replay.stat().st_size:  # Nothing has been started. Otherwise it is evidence.
                replay.unlink()
            raise
        if author_files is not None:
            for seat, log in enumerate(report.logs):
                _ = (author_files / f"bot{seat}.log").write_bytes(log)
        return report
