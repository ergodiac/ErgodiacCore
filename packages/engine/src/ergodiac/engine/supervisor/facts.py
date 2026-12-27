"""What the match loop asks of a supervisor, and the facts that it gets back."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Protocol, final

from ergodiac.core.models import JsonObject
from ergodiac.engine.supervisor.launch import Protections

__all__ = ["Bot", "Fact", "FactKind", "Supervisor"]

type FactKind = Literal[
    "reply",
    "too_long",
    "timeout",
    "exited",
    "limit_exceeded",
    "not_started",
    "supervisor_failed",
]


@final
@dataclass(frozen=True, slots=True)
class Fact:
    """Something that happened to one bot.

    Attributes:
        kind: What happened.
        at: When, in nanoseconds of the supervisor's clock.
        line: For a `reply`, the line without its newline.
        detail: An explanation for the organiser. It never holds what a bot wrote.
        by_bot: For `not_started`, whether the bot's own command or files are the cause.
    """

    kind: FactKind
    at: int
    line: bytes = b""
    detail: str = ""
    by_bot: bool = True


class Bot(Protocol):
    """One running bot, as the match loop sees it."""

    @property
    def started(self) -> int:
        """When the bot was started, which is when its time for the handshake starts."""
        ...

    @property
    def cpu_ns(self) -> int | None:
        """The processor time that the bot has used, or None if the system does not say."""
        ...

    def send(self, data: bytes, *, asks: bool = False) -> None:
        """Write to the bot, without waiting for it to read.

        Args:
            data: Whole lines.
            asks: Whether they hold a request, so that the bot may write one more line.
        """
        ...

    def poll(self, deadline: int) -> Fact | None:
        """Take the next fact, without waiting.

        Args:
            deadline: When the bot must have answered.

        Returns:
            The fact, or None if nothing has happened yet and there is still time.
        """
        ...

    def judge_unread(self, at: int) -> Fact | None:
        """Judge what still waits for the bot, because its answer has ended its time.

        `poll` does the same at the deadline.

        Args:
            at: When the answer came.

        Returns:
            None, or a final `limit_exceeded`. A bot cannot have read a request if that much waits.
        """
        ...

    def pause(self) -> None:
        """Stop the bot until `resume`. It keeps everything, but gets no processor time."""
        ...

    def resume(self) -> None:
        """Let the bot go on."""
        ...

    def end(self) -> None:
        """End the bot by force, with its children."""
        ...

    def take_log(self) -> bytes:
        """Return what the bot wrote to standard error, up to the limit."""
        ...


class Supervisor(Protocol):
    """Runs the bots of one match."""

    @property
    def protections(self) -> Protections:
        """What holds in this match."""
        ...

    @property
    def report(self) -> JsonObject:
        """How the bots are run and what is enforced, for the replay's header. It is public."""
        ...

    def start(self) -> Sequence[Bot]:
        """Start every bot, in seat order. A bot that cannot start says so in its facts."""
        ...

    def now(self) -> int:
        """The time, in nanoseconds of a clock that never goes backwards."""
        ...

    def changes(self) -> int:
        """A number that changes whenever a bot has a new fact. Read it before you poll."""
        ...

    def wait(self, seen: int, until: int) -> None:
        """Wait until something changes.

        Args:
            seen: What `changes` returned before the last poll. If it is different now, this returns
                at once, so no fact is missed.
            until: Return at this time in any case.
        """
        ...

    def stop(self, grace_ms: int) -> Sequence[bool]:
        """Close the input of every bot, wait for them to exit, and end the rest by force.

        Args:
            grace_ms: How long all of them together may take.

        Returns:
            For each bot, whether it had to be ended by force.
        """
        ...
