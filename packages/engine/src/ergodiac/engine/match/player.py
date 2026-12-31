"""One player in a match: what the bot is sent, and what its lines mean."""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal, final

from ergodiac.core.messages import (
    Action,
    BadMessage,
    Error,
    Event,
    EventItem,
    Ready,
    decode_reply,
    encode,
)
from ergodiac.core.models import JsonObject
from ergodiac.engine.supervisor.facts import Bot, Fact

__all__ = ["Answer", "MachineError", "Player"]

type Status = Literal["ok", "timeout", "invalid", "error", "crash", "protocol", "limit_exceeded"]

_MAX_REASON = 200


class MachineError(Exception):
    """Ergodiac or the machine failed, so the match is void and nobody is to blame."""


@final
@dataclass(frozen=True, slots=True)
class Answer:
    """What became of one request.

    Attributes:
        status: The kind of failure, or `ok`.
        action: The bot's action, if the status is `ok`.
        code: What was wrong.
        reason: The explanation that the bot is given.
        wall_ns: The time from the start of the step.
        missed: Whether the deadline passed without the answer, whatever else the bot wrote.
        busy: Whether the bot owed an earlier answer when it was asked.
        cpu_ns: The processor time that the bot used, if the system says.
    """

    status: Status
    action: JsonObject | None = None
    code: str | None = None
    reason: str | None = None
    wall_ns: int = 0
    missed: bool = False
    busy: bool = False
    cpu_ns: int | None = None


@final
class _Open:
    """A request that has been sent and not yet answered."""

    def __init__(self, start: int, allowance: int, deadline: int, cpu_ns: int | None) -> None:
        self.start = start
        self.allowance = allowance
        self.deadline = deadline
        self.cpu_ns = cpu_ns
        self.bad: BadMessage | None = None
        self.busy: bool | None = None  # Known once everything that came before it has been read.


def _explain(error: Error) -> str:
    """Repeat what a bot says about its failure, as printable ASCII."""
    text = error.message.encode("unicode_escape").decode("ascii")
    return f"the bot's code failed: {text}"[:_MAX_REASON]


def _event_lines(items: tuple[EventItem, ...]) -> Iterable[bytes]:
    """Write events in as few lines as needed."""
    try:
        yield encode(Event(events=items))
    except ValueError:
        if len(items) == 1:
            raise
        half = len(items) // 2
        yield from _event_lines(items[:half])
        yield from _event_lines(items[half:])


@final
class Player:
    """Keeps the account of one bot's requests: the bank, late answers and failures."""

    def __init__(self, bot: Bot, bank_ns: int, *, pauses: bool) -> None:
        """Start the account.

        Args:
            bot: The running bot.
            bank_ns: The extra time for the match.
            pauses: Whether the bot is stopped while it is not being asked.
        """
        self._bot = bot
        self._pauses = pauses
        self._bank = bank_ns
        self._open: _Open | None = None
        self._missed = 0
        self._answered = 0
        self.asked = 0
        self.running = True
        self.name: str | None = None
        self.failures = 0
        self.missed_in_a_row = 0

    @property
    def deadline(self) -> int:
        """When the current request ends."""
        return self._current.deadline

    @property
    def _current(self) -> _Open:
        if self._open is None:
            message = "the player has no request now"
            raise RuntimeError(message)
        return self._open

    @property
    def bank_ms(self) -> int:
        """What is left in the bank, rounded down."""
        return self._bank // 1_000_000

    def pause(self) -> None:
        """Stop the bot until its next request, unless the game lets it think."""
        if self._pauses and self.running:
            self._bot.pause()

    def end(self) -> None:
        """End the bot by force. It gets nothing more."""
        self.running = False
        self._bot.end()

    def take_log(self) -> bytes:
        """Return what the bot wrote to standard error."""
        return self._bot.take_log()

    def say_goodbye(self, end: bytes) -> None:
        """Send `end`, if the bot is still running."""
        if self.running:
            self._bot.send(end)

    # The handshake.

    def greet(self, hello: bytes) -> None:
        """Send `hello`."""
        self._bot.send(hello)

    def shake(self, handshake_ns: int) -> tuple[Status, str] | None:
        """Look for `ready`.

        Args:
            handshake_ns: The time for the handshake.

        Returns:
            None if the bot has not answered yet, or `ok` or the failure, with an explanation.

        Raises:
            MachineError: If the bot could not be started, and it is not to blame.
        """
        while (fact := self._bot.poll(self._bot.started + handshake_ns)) is not None:
            if fact.kind == "too_long":
                continue
            if fact.kind != "reply":
                self._check_machine(fact)
                self.end()
                status = self._failure(fact)
                return status, fact.detail or "it was not ready in time"
            try:
                message = decode_reply(fact.line)
            except BadMessage:
                continue  # Such as the greeting of a library.
            if isinstance(message, Ready):
                self.name = message.name
                self.pause()
                return "ok", ""
            if isinstance(message, Error):
                self.end()
                return "crash", "it sent error"
        return None

    # Requests.

    def tell(self, items: tuple[EventItem, ...]) -> None:
        """Send events and notices. A bot that has ended gets nothing.

        Raises:
            ValueError: If one event is too long for a line.
        """
        if items and self.running:
            self._bot.send(b"".join(_event_lines(items)))

    def number(self) -> int:
        """Count a new request, and give its number. This also counts one that is never sent."""
        self.asked += 1
        return self.asked

    def ask(self, act: bytes, start: int, allowance: int) -> None:
        """Send a request, whose clock starts at `start`."""
        self._open = _Open(start, allowance, start + allowance + self._bank, self._bot.cpu_ns)
        self._bot.send(act, asks=True)

    def wake(self) -> None:
        """Let the bot go on, just before its clock starts."""
        if self._pauses:
            self._bot.resume()

    def collect(self) -> Answer | None:
        """Read what the bot has written.

        Returns:
            What became of the request, or None if it is still open.

        Raises:
            MachineError: If the supervisor failed.
        """
        request = self._current
        while (fact := self._bot.poll(request.deadline)) is not None:
            wall = max(0, fact.at - request.start)
            if fact.at > request.start:
                _ = self._decide_busy(request)
            if fact.kind == "timeout":
                return self._miss(request, wall)
            if fact.kind not in {"reply", "too_long"}:
                self._check_machine(fact)
                self.end()
                status = self._failure(fact)
                return Answer(
                    status,
                    code=status,
                    reason=fact.detail,
                    wall_ns=wall,
                    busy=self._decide_busy(request),
                )
            try:
                message = self._read(fact)
            except BadMessage as error:
                request.bad = request.bad or error
                continue
            if message.id is None:
                self.end()
                return Answer(
                    "crash",
                    code="crash",
                    reason="the bot sent error",
                    wall_ns=wall,
                    busy=self._decide_busy(request),
                )
            if message.id == self.asked:
                if (broken := self._bot.judge_unread(fact.at)) is not None:
                    self.end()
                    status = self._failure(broken)
                    return Answer(
                        status,
                        code=status,
                        reason=broken.detail,
                        wall_ns=wall,
                        busy=self._decide_busy(request),
                    )
                return self._answer(request, message, wall)
            self._answered = max(self._answered, message.id)  # A late answer, which is dropped.
        return None

    def _read(self, fact: Fact) -> Action | Error:
        """Read a line: an answer, or an `error` without an `id`, which can come at any time."""
        if fact.kind == "too_long":
            code, reason = "too_long", "the line has too many bytes"
            raise BadMessage(code, reason)
        message = decode_reply(fact.line)
        if isinstance(message, Error) and message.id is None:
            return message
        if isinstance(message, Ready) or not 1 <= (message.id or 0) <= self.asked:
            code, reason = "not_asked_for", f"nobody asked for this {message.type}"
            raise BadMessage(code, reason)
        return message

    def _answer(self, request: _Open, message: Action | Error, wall: int) -> Answer:
        self._bank -= max(0, wall - request.allowance)
        self.missed_in_a_row = 0
        busy, cpu = self._close(request)
        self._answered = self.asked
        if (bad := request.bad) is not None:
            return Answer("protocol", None, bad.code, bad.reason, wall, busy=busy, cpu_ns=cpu)
        if isinstance(message, Error):
            return Answer("error", None, "error", _explain(message), wall, busy=busy, cpu_ns=cpu)
        return Answer("ok", message.action, wall_ns=wall, busy=busy, cpu_ns=cpu)

    def _miss(self, request: _Open, wall: int) -> Answer:
        self._bank = 0
        self.missed_in_a_row += 1
        busy, cpu = self._close(request)
        self._missed = self.asked
        status, code, reason = "timeout", "timeout", "no answer in time"
        if (bad := request.bad) is not None:
            status, code, reason = "protocol", bad.code, bad.reason
        return Answer(status, None, code, reason, wall, missed=True, busy=busy, cpu_ns=cpu)

    def _decide_busy(self, request: _Open) -> bool:
        """Say whether the bot owed an answer when it was asked."""
        if request.busy is None:
            request.busy = self._answered < self._missed
        return request.busy

    def _close(self, request: _Open) -> tuple[bool, int | None]:
        """End a request. Say whether the bot was busy, and what processor time it has used."""
        self.pause()
        busy = self._decide_busy(request)
        self._open = None
        before, after = request.cpu_ns, self._bot.cpu_ns
        return busy, None if before is None or after is None else max(0, after - before)

    @staticmethod
    def _check_machine(fact: Fact) -> None:
        if fact.kind == "supervisor_failed" or (fact.kind == "not_started" and not fact.by_bot):
            message = f"a bot could not be run: {fact.detail}"
            raise MachineError(message)

    @staticmethod
    def _failure(fact: Fact) -> Status:
        match fact.kind:
            case "timeout" | "limit_exceeded":
                return fact.kind
            case _:
                return "crash"
