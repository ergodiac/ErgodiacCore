"""Plain data for a starter to carry out."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import final

__all__ = ["Plan"]


@final
@dataclass(frozen=True, slots=True)
class Plan:
    """How to start a bot, without holding anything open.

    Attributes:
        command: The first words of the command, before naming any open files.
        folder: The working folder.
        environment: The settings to pass on, as a plain dictionary.
        files: Each option for a file without a name, and its content. The starter adds the
            option and the open number to the command.
        status: The option for the writing end of the status pipe, or None. The starter adds
            the option and the open number after the files, and keeps the reading end.
        arguments: The words to add after the open file and pipe numbers.
        own_session: Whether to make a session of its own. Otherwise it gets its own process group.
        group: The path of the control group in which the bot will run, or None.
        memory_bytes: The limit on memory that the starter must set, or None.
        processes: The limit on processes that the starter must set, or None.
    """

    command: tuple[str, ...]
    folder: str
    environment: Mapping[str, str]
    files: tuple[tuple[str, bytes], ...] = ()
    status: str | None = None
    arguments: tuple[str, ...] = ()
    own_session: bool = False
    group: str | None = None
    memory_bytes: int | None = None
    processes: int | None = None

    def __post_init__(self) -> None:
        # A caller may supply another kind of mapping, which may not be picklable.
        object.__setattr__(self, "environment", dict(self.environment))
