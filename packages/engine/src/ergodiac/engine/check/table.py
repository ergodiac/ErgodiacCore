"""One match of the game that is being tested, played step by step."""

import hashlib
import json
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import cast, final

from ergodiac.core.boundary import (
    ConfigError,
    Description,
    GameError,
    Host,
    Position,
    Refuse,
    Reply,
    Request,
    plain,
)
from ergodiac.core.env.choices import simplest
from ergodiac.core.env.game import GameClass
from ergodiac.core.legal import violation
from ergodiac.core.local import GameSide
from ergodiac.core.models import JsonObject
from ergodiac.core.outcome import Outcome
from ergodiac.core.rng import Rng
from ergodiac.core.seeds import GameSeed
from ergodiac.engine.check.choose import Chooser, listed_action, mutate
from ergodiac.engine.check.report import Steps

__all__ = [
    "FAULTS",
    "MOST_STEPS",
    "STOP",
    "BrokenError",
    "Failures",
    "Replay",
    "StuckError",
    "Subject",
    "Table",
    "accept",
    "base_action",
    "choose_action",
    "is_position",
    "play",
    "send",
]

STOP = b'{"call":"stop"}'
"""The command for the result of the position as it stands."""

MOST_STEPS = 200
"""How much of a long match is played, except where the whole match matters."""


FAULTS = ("timeout", "invalid", "error", "crash", "protocol", "limit_exceeded")


class BrokenError(Exception):
    """The game broke the rule that is being tested."""

    def __init__(self, message: str, steps: Steps, code: str = "") -> None:
        super().__init__(message)
        self.message: str = message
        self.steps: Steps = steps
        # The check that found it, where one test serves for several.
        self.code: str = code


class StuckError(Exception):
    """The checker cannot go on with a match. The game may be right."""


@final
@dataclass(slots=True)
class Subject:
    """The game that is being tested, with its settings.

    Attributes:
        game: The game's class.
        config: The settings that the caller gave.
        about: The game's description.
        described: The answer to `describe`, as the game sent it.
        seen: What the matches had in them: `free` and `listed` rules, `draws`, `hidden` values,
            `moved` if a change to a draw or an action also changed a hidden value, and `swapped` if
            an action of a free rule was changed.
        examples: Actions for the free rules, which the caller gave.
        largest_bytes: The size of the largest position.
        slowest_ms: The time of the slowest step.
    """

    game: GameClass
    config: JsonObject
    about: Description
    described: bytes
    examples: tuple[JsonObject, ...] = ()
    seen: set[str] = field(default_factory=set)
    largest_bytes: int = 0
    slowest_ms: float = 0.0

    def table(self, chooser: Chooser) -> "Table":
        """Prepare a match with a random seed and number of players."""
        players = self.about.min_players
        players += chooser.place(self.about.max_players - players + 1)
        digest = hashlib.sha256(f"ergodiac check {chooser.below(1 << 32)}".encode())
        return Table(self, players, GameSeed(digest.hexdigest()))

    def played(self, chooser: Chooser, usual: int | None = None) -> "Table":
        """Play a match of random legal actions.

        Args:
            chooser: Makes the choices.
            usual: How many steps a match usually has. If it is given, some players forfeit, or have
                a fault if the game handles them.

        Returns:
            The match.
        """
        table = self.table(chooser)
        failures = None if usual is None else Failures(self, chooser, usual)
        for _ in play(table, chooser, failures=failures):
            pass
        return table

    def again(self, steps: Steps) -> "Table":
        """Play a match again."""
        table = Table(self, steps.players, GameSeed(steps.seed))
        table.start()
        for replies in steps.replies:
            table.step(replies)
        return table


def send(side: GameSide, command: bytes) -> bytes:
    """Send a command to a game.

    Raises:
        GameError: If the game fails in any way.
    """
    try:
        return side.exchange(command)
    except GameError:
        raise
    except ConfigError as error:
        message = f"the game refuses the settings that it filled in itself: {error}"
        raise GameError(message) from error
    except (Exception, SystemExit) as error:
        message = f"the game failed: {type(error).__name__}: {error}"
        raise GameError(message) from error


def is_position(command: bytes) -> bool:
    """Whether the answer to a command is a position."""
    return command.startswith((b'{"call":"start"', b'{"call":"step"'))


@final
class Replay:
    """Sends the commands of a match again, one by one. This is much faster than a new `Table`."""

    def __init__(self, table: "Table", make_rng: Callable[[GameSeed], Rng] = Rng) -> None:
        """Prepare to play a match again.

        Args:
            table: The match. It may still go on.
            make_rng: How to make the source of random values.
        """
        self.table = table
        self.side = GameSide(table.subject.game, make_rng=make_rng)
        self.sent = 0

    @property
    def left(self) -> bool:
        """Whether there are more commands."""
        return self.sent < len(self.table.log)

    def same(self) -> bool:
        """Send the next command.

        Returns:
            Whether the answer is the same.

        Raises:
            GameError: If the game fails.
        """
        command, answer = self.table.log[self.sent]
        self.sent += 1
        return send(self.side, command) == answer

    def steps(self, note: str = "") -> Steps:
        """Say how to repeat the match so far."""
        positions = sum(is_position(command) for command, _ in self.table.log[: self.sent])
        whole = self.table.steps(note)
        return Steps(whole.players, whole.seed, whole.replies[: max(positions - 1, 0)], note)


@final
class Table:
    """One match, with a record of everything that the game answered."""

    def __init__(
        self,
        subject: Subject,
        players: int,
        seed: GameSeed,
        make_rng: Callable[[GameSeed], Rng] = Rng,
    ) -> None:
        """Prepare a match. `start` starts it.

        Args:
            subject: The game.
            players: The number of players.
            seed: The game's seed.
            make_rng: How to make the source of random values.
        """
        self.subject = subject
        self.players = players
        self.seed = seed
        self.side = GameSide(subject.game, make_rng=make_rng)
        # Every command and its answer, also for `refuse`.
        self.log: list[tuple[bytes, bytes]] = []
        self.times_ms: list[float] = []
        self.replies: list[tuple[Reply, ...]] = []
        self.asked: tuple[Request, ...] = ()
        self.accepted: dict[str, JsonObject] = {}
        self.positions: list[Position] = []
        self._last = subject.described
        self._took_ms = 0.0
        # A description takes longer than many steps, so the first one serves for every match.
        self._host = Host(self._exchange, subject.config)

    def _exchange(self, command: bytes) -> bytes:
        if command.startswith(b'{"call":"describe"'):
            return self.subject.described
        began = time.perf_counter()
        self._last = send(self.side, command)
        self._took_ms = (time.perf_counter() - began) * 1000
        self.log.append((command, self._last))
        return self._last

    @property
    def position(self) -> Position:
        """The position now."""
        return self.positions[-1]

    def _note(self, position: Position) -> None:
        self.times_ms.append(self._took_ms)
        self.positions.append(position)
        subject = self.subject
        subject.largest_bytes = max(subject.largest_bytes, len(self._last))
        if position.draws:
            subject.seen.add("draws")
        if b'"$hidden"' in self._last:
            subject.seen.add("hidden")

    def start(self) -> None:
        """Start the match."""
        self._note(self._host.start(self.players, self.seed))

    def step(self, replies: Sequence[Reply]) -> None:
        """Play one step."""
        self.replies.append(tuple(replies))
        self.asked = self.position.requests
        try:
            self._note(self._host.step(replies))
        except ValueError as error:
            message = f"refuse first allowed an action and then did not: {error}"
            raise GameError(message) from error

    def refusal(self, seat: int, action: JsonObject) -> str | None:
        """Ask why an action is illegal, or get None if it is legal.

        It does what `Host.problem` does. But a failure in `refuse` does not end the match here, so
        the other checks can go on, and the reason is the one that the game gave.
        """
        legal = next(r.legal for r in self.position.requests if r.seat == seat)
        if (found := violation(action, legal)) is not None:
            return found.reason
        if not any(rule.free and rule.kind == action["kind"] for rule in legal):
            return None
        try:
            _ = plain(action, "the action")
        except GameError as error:
            return str(error)  # The runner does not ask the game about such an action.
        command = Refuse(seat=seat, action=action).model_dump_json().encode()
        reason = cast("dict[str, object]", json.loads(self._exchange(command)))["reason"]
        if not isinstance(reason, str | None):
            message = f"refuse gave a reason that is not text but {type(reason).__name__}"
            raise GameError(message)
        return reason

    def score(self) -> None:
        """Ask for the result of the position as it stands, without ending the match.

        Raises:
            GameError: If the result is wrong.
        """
        try:
            outcome = Outcome.model_validate_json(self._exchange(STOP))
        except ValueError as error:
            raise GameError(str(error)) from error
        out = {reply.seat for replies in self.replies for reply in replies if reply.forfeit}
        if len(outcome.scores) != self.players or not out <= set(outcome.forfeits):
            message = "the result does not fit the players"
            raise GameError(message)

    def stop(self) -> None:
        """Stop the match as the runner does."""
        _ = self._host.stop()

    def steps(self, note: str = "") -> Steps:
        """Say how to repeat the match so far."""
        return Steps(self.players, self.seed.hex, tuple(self.replies), note)

    def sent_free(self) -> bool:
        """Whether the last step had an action that only a free rule allowed."""
        rules = {request.seat: request.legal for request in self.asked}
        return any(
            rule.free and reply.action is not None and rule.kind == reply.action["kind"]
            for reply in self.replies[-1]
            for rule in rules.get(reply.seat, ())
        )


def base_action(table: Table, request: Request, kind: str, chooser: Chooser) -> JsonObject:
    """Find an action of a free kind to start from: an example, one that worked, or the default."""
    examples = [action for action in table.subject.examples if action["kind"] == kind]
    if examples and (kind not in table.accepted or chooser.below(2)):
        return chooser.one(examples)
    if kind in table.accepted:
        return table.accepted[kind]
    if request.default is not None and request.default["kind"] == kind:
        return request.default
    return {"kind": kind}


def accept(table: Table, request: Request, action: JsonObject) -> None:
    """Note an action of a free kind that `refuse` allowed."""
    table.accepted[str(action["kind"])] = action
    # In Python 1, 1.0 and True are equal, so a game that compares with its default allows them.
    if action != request.default:
        table.subject.seen.add("accepted")


def choose_action(table: Table, request: Request, chooser: Chooser) -> JsonObject:
    """Choose a legal action.

    Args:
        table: The match.
        request: Who must act, and what they may do.
        chooser: Makes the choices.

    Returns:
        The action.

    Raises:
        StuckError: If every rule is free, and no legal action was found.
    """
    rule = chooser.one(request.legal)
    table.subject.seen.add("free" if rule.free else "listed")
    # The runner plays the default action when a bot fails, so it must work as well.
    if request.default is not None and chooser.below(8) == 7:  # noqa: PLR2004  # reason: one time in eight
        return request.default
    if not rule.free:
        return listed_action(rule, chooser)
    base = base_action(table, request, rule.kind, chooser)
    tries = [mutate(base, request.observation, chooser) for _ in range(1 + chooser.below(3))]
    tries.insert(chooser.below(2) * len(tries), base)
    for action in tries:
        try:
            if table.refusal(request.seat, action) is None:
                accept(table, request, action)
                return action
        except GameError:
            continue  # The check `refuse` reports this.
    safe = request.default or simplest(request.legal)
    if safe is None:
        message = "no legal action was found, because every rule is free and there is no default"
        raise StuckError(message)
    return safe


@final
class Failures:
    """Decides which bots fail in a match, and when."""

    def __init__(self, subject: Subject, chooser: Chooser, usual: int) -> None:
        """Choose how the bots of one match fail.

        Args:
            subject: The game.
            chooser: Makes the choices.
            usual: How many steps a match usually has. The first failure comes within these.
        """
        self._chooser = chooser
        self._kinds = ("forfeit", *(FAULTS if subject.about.handles_faults else ()))
        self._quiet = chooser.below(max(usual, 1))
        # One failure alone shows best what follows from it.
        self._once = chooser.below(2) == 1
        self._late: set[int] = set()
        self.used = False

    def choose(self, step: int, seats: Sequence[int]) -> dict[int, Reply]:
        """Choose who fails in this step, and how."""
        if step < self._quiet or (self._once and self.used):
            return {}
        if self._once:
            failing = [self._chooser.one(seats)]
        elif self._chooser.below(4) == 1:
            # Sometimes everybody who is asked forfeits in the same step.
            self.used = True
            return {seat: Reply(seat=seat, forfeit=True) for seat in seats}
        else:
            most = 3 + len(self._kinds)
            failing = [seat for seat in seats if self._chooser.below(most) >= 3]  # noqa: PLR2004  # reason: three parts of a player's chances are to go on
        self.used = self.used or bool(failing)
        replies: dict[int, Reply] = {}
        for seat in failing:
            kind = self._chooser.one(self._kinds)
            forfeit = kind == "forfeit"
            missed = kind in {"timeout", "protocol"}
            # Only a bot that has missed a request can still be busy with it.
            busy = missed and seat in self._late and self._chooser.below(2) == 1
            replies[seat] = Reply(
                seat=seat, fault=None if forfeit else kind, forfeit=forfeit, busy=busy
            )
            if missed:
                self._late.add(seat)
        return replies


def play(
    table: Table, chooser: Chooser, most: int = MOST_STEPS, failures: Failures | None = None
) -> Iterator[Position]:
    """Play a match of random legal actions.

    Args:
        table: The match, which has not started.
        chooser: Makes the choices.
        most: When to stop.
        failures: Which bots fail, or None if none does.

    Yields:
        Each position, from the first.
    """
    table.start()
    yield table.position
    while not table.position.over and len(table.replies) < most:
        requests = table.position.requests
        seats = [request.seat for request in requests]
        failed = {} if failures is None else failures.choose(len(table.replies), seats)
        table.step(
            [
                failed.get(r.seat) or Reply(seat=r.seat, action=choose_action(table, r, chooser))
                for r in requests
            ]
        )
        yield table.position
    if not table.position.over and most == MOST_STEPS:
        table.subject.seen.add("cut")
