"""Plays one game of a ladder in a process of its own.

A game can have a mistake and never end. Only a process of its own can then be stopped, together
with its bots, while the ladder goes on.
"""

import gzip
import shutil
import subprocess
import sys
from pathlib import Path
from stat import S_ISREG
from typing import Final, Never, cast

from pydantic import Field

from ergodiac.cli.files import is_file
from ergodiac.cli.find import find_game
from ergodiac.cli.problem import Problem, Stopped
from ergodiac.cli.stopping import bot_launcher
from ergodiac.core.boundary import GameError
from ergodiac.core.local import connect
from ergodiac.core.models import InputModel, PlainObject
from ergodiac.core.replay import Fault, Replay, Result
from ergodiac.core.replay_file import read_replay
from ergodiac.engine import MatchRequest, run_match
from ergodiac.engine.run import best_launcher
from ergodiac.engine.supervisor import Fence, Launcher

__all__ = ["BotGoneError", "Task", "main", "play_apart"]

_REPLAY = "replay.jsonl"
_WRONG = 3  # The exit status if the match could not even be tried.
_CHANGED = ".changed-seat"
_GRACE = 10  # So many seconds has the process to end its bots.


class BotGoneError(Exception):
    """The ladder must look at its bots again before playing."""

    def __init__(self, bots: set[str]) -> None:
        """Name the bots whose files changed."""
        super().__init__(", ".join(sorted(bots)))
        self.bots: Final = bots


class Task(InputModel):
    """What the new process must do.

    Attributes:
        game: The game, as the user named it.
        config: Its settings.
        request: The bots and the limits.
        folder: An empty folder for the replay and the files of the authors.
        fence_holds: The ladder has recently tried the fence and found every protection holds.
    """

    game: str
    config: PlainObject = Field(default_factory=dict)
    request: MatchRequest
    folder: Path
    fence_holds: bool = False


def play_apart(task: Task, seconds: float) -> tuple[Replay | None, Result]:
    """Play a game in a new process.

    Args:
        task: What to play.
        seconds: The most time that it may take, with the start of the bots.

    Returns:
        The replay, or None if there is none that can be read, and the result. A game that takes
        too long is void because of the game, and no bot is blamed.

    Raises:
        Problem: If the game cannot be played at all, so that trying again would not help.
        BotGoneError: If a bot's files changed and the game did not complete.
    """
    before = [_bot_stamp(bot.folder) for bot in task.request.bots]
    if gone := {
        bot.name for bot, stamp in zip(task.request.bots, before, strict=True) if stamp is None
    }:
        _drop(task, gone)
    command = [sys.executable, "-m", "ergodiac.cli.ladder_game"]
    late = False
    with subprocess.Popen(  # noqa: S603  # reason: it runs this very file
        command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE
    ) as process:
        try:
            _, said = process.communicate(task.model_dump_json().encode(), timeout=seconds)
        except subprocess.TimeoutExpired:
            late = True
            said = _end(process)
        except BaseException:
            _ = _end(process)
            raise
    words = said.decode(errors="replace").strip()
    if process.returncode == _WRONG:
        changed = task.folder / _CHANGED
        if is_file(changed):
            seat = int(changed.read_text(encoding="utf-8"))
            _drop(task, {task.request.bots[seat].name})
        raise Problem(words)
    file = task.folder / _REPLAY
    replay = read_replay(file) if file.exists() else None
    if replay is not None and replay.result is not None:
        result = replay.result
    elif late:
        result = _void("game_error", f"the game was stopped, as it took more than {seconds:g} s")
    else:
        result = _void("host_fault", f"the process of the match ended early: {words[-500:]}")
    if result.status != "completed":
        changed_bots = {
            bot.name
            for bot, stamp in zip(task.request.bots, before, strict=True)
            if _bot_stamp(bot.folder) != stamp
        }
        if changed_bots:
            _drop(task, changed_bots)
    _compress(task.folder)
    return replay, result


def _bot_stamp(folder: Path) -> tuple[int, int, int, int, int] | None:
    """Remember the folder and entry point so that we can spot a replacement."""
    try:
        root = folder.stat()
        file = (folder / "bot.py").stat()
    except (FileNotFoundError, NotADirectoryError):
        return None
    if not S_ISREG(file.st_mode):
        return None
    return root.st_dev, root.st_ino, file.st_ino, file.st_ctime_ns, file.st_mtime_ns


def _drop(task: Task, bots: set[str]) -> Never:
    """Discard a game that will not be added to the ladder."""
    shutil.rmtree(task.folder)
    raise BotGoneError(bots)


def _end(process: subprocess.Popen[bytes]) -> bytes:
    """End the process, which ends its bots first."""
    process.terminate()
    try:
        return process.communicate(timeout=_GRACE)[1]
    except subprocess.TimeoutExpired:
        process.kill()
        return process.communicate()[1]


def _void(code: str, note: str) -> Result:
    return Result(status="void", outcome=None, faults=(Fault(seat=None, code=code),), notes=(note,))


def _compress(folder: Path) -> None:
    """Make the files small. They repeat themselves so much that a fortieth is left."""
    for file in folder.glob("*.jsonl"):
        small = file.with_name(f"{file.name}.gz")
        with file.open("rb") as source, gzip.open(small, "wb", compresslevel=6) as target:
            shutil.copyfileobj(source, target)
        file.unlink()


def main() -> int:
    """Play the game that standard input describes.

    Returns:
        The exit status. The result is in the replay.
    """
    task = Task.model_validate_json(sys.stdin.buffer.read())
    try:
        launcher: Launcher | None = None
        if task.request.ranked:
            if task.fence_holds:
                fence = Fence()
                fence.problems = {}
                launcher = fence
            else:
                launcher = best_launcher()
        with bot_launcher(launcher) as watch:
            host = connect(find_game(task.game), cast("dict[str, object]", task.config))
            try:
                _ = run_match(
                    task.request,
                    host,
                    task.folder / _REPLAY,
                    launcher=watch,
                    author_files=task.folder,
                )
            except (FileNotFoundError, NotADirectoryError) as error:
                filename = cast("str | None", error.filename)
                if filename is not None:
                    missing = Path(filename).absolute()
                    for seat, bot in enumerate(task.request.bots):
                        if missing.is_relative_to(bot.folder.absolute()):
                            # The parent may see the folder already restored.
                            _ = (task.folder / _CHANGED).write_text(str(seat), encoding="utf-8")
                            break
                raise
    except (Problem, GameError, ValueError, OSError) as error:
        print(error, file=sys.stderr)
        return _WRONG
    except Stopped as stopped:
        return stopped.status
    return 0


if __name__ == "__main__":
    sys.exit(main())
