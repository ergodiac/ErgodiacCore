"""The folder of a ladder: its settings, and the bots in it."""

import time
import tomllib
from collections.abc import Collection
from pathlib import Path
from typing import Annotated, Final, final

from pydantic import Field, ValidationError

from ergodiac.cli.bots import check_files
from ergodiac.cli.files import is_directory, is_file
from ergodiac.cli.find import printable
from ergodiac.cli.ladder_bot import BotReadError, read_bot
from ergodiac.cli.problem import Problem
from ergodiac.core.bots import bot_files, bot_hash
from ergodiac.core.clock import Clock
from ergodiac.core.models import InputModel, PlainObject
from ergodiac.engine import BotEntry
from ergodiac.engine.ladder import Entry, LadderRules, LadderStore

__all__ = ["LadderFolder", "LadderSettings"]

_EXAMPLE = """\
Create it with a text editor, for example with these two lines:
  game = "kaboom"
  players = 4"""


class LadderSettings(InputModel):
    """What stands in the file `ladder.toml`.

    Attributes:
        game: The game, as for `ergodiac match`.
        players: The number of players at a table.
        ranked: Whether to insist on every protection that this computer offers. Without it, the
            bots are ordinary programs that can read your files.
        seconds: The most time that a whole game may take.
        config: The settings of the game.
        clock: The time limits for the bots.
        rules: The settings of the ladder.
        authors: The author of each entry. One that is missing is its own author.
    """

    game: Annotated[str, Field(min_length=1)]
    players: Annotated[int, Field(ge=2)]
    ranked: bool = False
    seconds: Annotated[int, Field(ge=1)] = 900
    config: PlainObject = Field(default_factory=dict)
    clock: Clock = Clock(handshake_ms=10_000, per_move_ms=1_000, bank_ms=0)
    rules: LadderRules = LadderRules()
    authors: dict[str, str] = Field(default_factory=dict)


@final
class LadderFolder:
    """The folder of a ladder.

    Attributes:
        path: Where it is.
        settings: What its file `ladder.toml` says.
        database: The file with all results.
    """

    def __init__(self, path: Path) -> None:
        """Read the settings.

        Args:
            path: The folder.

        Raises:
            Problem: If there are none, or they are wrong.
        """
        self.path: Final = path
        file = path / "ladder.toml"
        if not is_file(file):
            message = f"a ladder needs a file {file}. {_EXAMPLE}"
            raise Problem(message)
        try:
            found = tomllib.loads(file.read_text(encoding="utf-8"))
            self.settings: Final = LadderSettings.model_validate(found)
        except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
            message = f"{file} cannot be read: {error}"
            raise Problem(message) from error
        except ValidationError as error:
            wrong = error.errors()[0]
            where = ".".join(map(str, wrong["loc"]))
            message = f"{file}: {printable(f'{where}: ' if where else '')}{wrong['msg']}"
            raise Problem(message) from error
        self.database: Final = path / "ladder.sqlite"
        self._reported: Final[dict[str, str]] = {}

    @property
    def bots(self) -> Path:
        """The folder with one folder for each entry."""
        return self.path / "bots"

    @property
    def packages(self) -> Path | None:
        """The folder of packages that the bots may import, if there is one."""
        folder = self.path / "packages"
        return folder if folder.is_dir() else None

    def bot(self, name: str) -> BotEntry:
        """Return how to start the bot of an entry."""
        return BotEntry(name=name, folder=self.bots / name)

    def refresh(
        self,
        store: LadderStore,
        *,
        starting: bool = True,
        omit: Collection[str] = (),
        unavailable: set[str] | None = None,
    ) -> list[str]:
        """Bring the entries up to date with the folder of the bots.

        A bot whose files have changed is a new version, and plays again if it was paused. One whose
        folder is not there any more has left. It can come back.

        Args:
            store: The file of the ladder.
            starting: Whether to insist that every bot folder can be used.
            omit: Bots that changed repeatedly while a game was starting.
            unavailable: If given, replace its contents with the names of folders that cannot
                be used on this scan.

        Returns:
            What has changed, for the organiser.

        Raises:
            Problem: If the bots folder cannot be found at startup, or a bot or its author
                settings are invalid at startup.
            OSError: If the ladder's own files cannot be read or written.
        """
        known = {entry.name: entry for entry in store.entries()}
        names = self._names(starting=starting)
        found, news, unreadable = self._read_entries(names, starting=starting, omit=omit)
        if unavailable is not None:
            unavailable.clear()
            unavailable.update(unreadable)
        if starting and (
            strange := set(self.settings.authors) - found.keys() - unreadable - known.keys()
        ):
            message = f"ladder.toml has an author for {sorted(strange)[0]!r}, but there is no bot"
            raise Problem(message)
        for name, entry in found.items():
            before = known.get(name)
            if before is None or before.version != entry.version:
                news.append(f"{name}: {'new' if before is None else 'a new version'}")
                store.put_entry(entry, fresh=True)
            elif before.gone or before.author != entry.author:
                news.append(f"{name}: {'back' if before.gone else 'another author'}")
                store.put_entry(entry.model_copy(update={"paused": before.paused}))
        for name, before in known.items():
            if name not in found and not before.gone:
                news.append(f"{name}: gone")
                store.put_entry(before.model_copy(update={"gone": True}))
        return news

    def _read_entries(
        self, names: list[str], *, starting: bool, omit: Collection[str]
    ) -> tuple[dict[str, Entry], list[str], set[str]]:
        found: dict[str, Entry] = {}
        news: list[str] = []
        unavailable = set(omit)
        for name in names:
            if name in omit:
                continue
            try:
                with read_bot(name):
                    if not is_directory(self.bots / name):
                        continue
                    unavailable.add(name)
                    if (entry := self._entry(name, starting=starting)) is not None:
                        found[name] = entry
                        unavailable.discard(name)
                        _ = self._reported.pop(name, None)
            except BotReadError as error:
                if starting:
                    raise error.error from None
                unavailable.add(name)
                if notice := self.sit_out(name, str(error)):
                    news.append(notice)
        return found, news, unavailable

    def sit_out(self, name: str, reason: str) -> str | None:
        """Report a new reason for sitting out until the bot can be used again."""
        if self._reported.get(name) == reason:
            return None
        self._reported[name] = reason
        return f"{name}: sitting out. {reason}"

    def can_wait(self, store: LadderStore, unavailable: set[str]) -> bool:
        """Say whether returning bots could fill a table without any paused bots."""
        entries = {entry.name: entry for entry in store.entries()}
        authors = {entry.author for entry in entries.values() if not entry.paused}
        authors.update(
            self.settings.authors.get(name, name) for name in unavailable - entries.keys()
        )
        return len(authors) >= self.settings.players

    def _names(self, *, starting: bool) -> list[str]:
        try:
            return sorted(
                folder.name
                for folder in self.bots.iterdir()
                if not folder.name.startswith((".", "_"))
            )
        except FileNotFoundError:
            if not starting:
                return []
        except NotADirectoryError:
            pass
        message = f"there is no folder {self.bots}. Put a folder with a bot.py for each bot in it"
        raise Problem(message)

    def _entry(self, name: str, *, starting: bool) -> Entry | None:
        bot = self.bot(name)
        for _attempt in range(2):
            if not _has_main(bot.folder, starting=starting):
                return None
            try:
                check_files(bot.folder)
                files = bot_files(bot.folder)
                if "bot.py" not in files:
                    continue
                version = bot_hash(bot.command, files)
            except (FileNotFoundError, NotADirectoryError):
                continue  # A file or folder changed between listing and reading it.
            return Entry(name=name, author=self.settings.authors.get(name, name), version=version)
        return None


def _has_main(folder: Path, *, starting: bool) -> bool:
    """Give a bot folder that still exists time to finish a change."""
    until = time.monotonic() + 1
    while not is_file(folder / "bot.py"):
        if not is_directory(folder):
            return False
        if not starting or time.monotonic() >= until:
            message = f"the folder {folder} has no bot.py"
            raise Problem(message)
        time.sleep(0.05)
    return True
