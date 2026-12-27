"""The checks that need only ordinary matches, one function for each.

Each function returns how often it tested its rule. It raises `BrokenError` if the game broke the
rule. A `GameError` means that the match failed in a way that another check reports, so the match
does not count.

Some functions take `Matches`, which gives the next match that has been played. So the same matches
can serve for several checks.
"""

import json
from collections.abc import Callable, Mapping
from copy import deepcopy
from typing import cast, final

from pydantic import BaseModel

from ergodiac.core.boundary import GameError, Position, Reply
from ergodiac.engine.check.choose import Chooser, mutate
from ergodiac.engine.check.table import (
    BrokenError,
    Failures,
    Replay,
    StuckError,
    Subject,
    Table,
    accept,
    base_action,
    choose_action,
    is_position,
    play,
)

__all__ = [
    "Matches",
    "Played",
    "Survey",
    "answers",
    "ends",
    "forfeits",
    "legal",
    "questions",
    "refuse",
    "repeatable",
    "score",
    "separate",
    "speed",
    "wrong_answer",
]

_NOTABLE_MS = 5
_REFUSE_STEPS = 40
_LONGEST = 100_000


type Matches = Callable[[], Table]


def wrong_answer(table: Table, error: GameError) -> BrokenError:
    """Say that a match failed."""
    message = f"The game sent a wrong answer or failed: {error}."
    return BrokenError(message, table.steps())


def _wrong_rule(table: Table, error: GameError) -> BrokenError | None:
    """Say what is wrong if the game failed on an action that a rule listed."""
    if not str(error).startswith("apply failed") or table.sent_free():
        return None
    message = (
        f"legal() allowed an action that the game could not apply: {error}. "
        "Correct the rule in legal(), or make apply() accept the action. If several players act in "
        "the step, their actions must also work together."
    )
    return BrokenError(message, table.steps())


def answers(subject: Subject, chooser: Chooser) -> int:
    """Every answer passes the runner's checks, and no method fails."""
    table = subject.table(chooser)
    try:
        for _ in play(table, chooser):
            pass
    except GameError as error:
        raise wrong_answer(table, error) from error
    return 1


def legal(subject: Subject, chooser: Chooser) -> int:
    """`apply` accepts every action that the rules list."""
    table = subject.table(chooser)
    try:
        for _ in play(table, chooser):
            pass
    except GameError as error:
        if (broken := _wrong_rule(table, error)) is not None:
            raise broken from error
        raise
    return 1


@final
class Played:
    """Matches that went well, for the checks that play a match again.

    A match takes many times the size of its answers in memory. So a long run keeps only the first.

    Attributes:
        kept: The matches that are still there.
        lengths: The number of steps of each match, also of those that were not kept.
        ended: How many of all the matches came to their end.
    """

    def __init__(self, most_bytes: float) -> None:
        self.kept: list[Table] = []
        self.lengths: list[int] = []
        self.ended = 0
        self._left = most_bytes

    def add(self, table: Table) -> None:
        """Note a match, and keep it if there is still room."""
        self.lengths.append(len(table.replies))
        self.ended += table.position.over
        if self._left > 0:
            self.kept.append(table)
            self._left -= sum(len(answer) for _, answer in table.log)


@final
class Survey:
    """Plays the matches that serve for most of the checks, and tests four of them on the way.

    Attributes:
        played: The matches that went well.
        counted: How often each of the four was tested.
        broken: The first failure of each, and of `questions` if the library noticed it.
    """

    def __init__(self, subject: Subject, played: Played) -> None:
        self.subject = subject
        self.played = played
        self.counted: dict[str, int] = dict.fromkeys(("answers", "legal", "score", "speed"), 0)
        self.broken: dict[str, BrokenError] = {}

    def play(self, chooser: Chooser) -> int:
        """Play one match. It makes the same choices as the separate checks do."""
        table = self.subject.table(chooser)
        try:
            for position in play(table, chooser):
                if table.replies and not table.sent_free():
                    self.counted["legal"] += len(table.replies[-1])
                self._test("speed", table, _check_speed)
                if not position.over:
                    self._test("score", table, _check_score)
        except GameError as error:
            _ = self.broken.setdefault("answers", wrong_answer(table, error))
            if str(error).startswith(_NOT_QUIET):
                # The library itself notices a question that draws or emits.
                message = f"A question did more than answer: {error}. {_QUESTIONS}"
                _ = self.broken.setdefault("questions", BrokenError(message, table.steps()))
            if (broken := _wrong_rule(table, error)) is not None:
                _ = self.broken.setdefault("legal", broken)
            raise
        self.counted["answers"] += 1
        self.played.add(table)
        return 1

    def _test(self, code: str, table: Table, test: Callable[[Table], None]) -> None:
        if code in self.broken:
            return
        try:
            test(table)
        except BrokenError as broken:
            self.broken[code] = broken
        else:
            self.counted[code] += 1


def repeatable(match: Matches, chooser: Chooser) -> int:
    """The same match gives the same bytes."""
    del chooser  # Every check has the same parameters.
    again = Replay(match())
    message = (
        "The same settings, seed and replies gave a different match. Draw every random value from "
        "self.rng, keep everything about the match in self, and do not use the time or files."
    )
    try:
        while again.left:
            if not again.same():
                raise BrokenError(message, again.steps())
    except GameError as error:
        raise BrokenError(f"{message} The second time it failed: {error}.", again.steps()) from None
    return 1


def _text(value: object) -> str:
    """Write an answer as JSON, to compare it."""

    def convert(item: object) -> object:
        if isinstance(item, BaseModel):
            return item.model_dump(mode="json")
        if isinstance(item, Mapping):
            return dict(cast("Mapping[object, object]", item))
        message = f"{type(item).__name__} is not plain data"
        raise TypeError(message)

    return json.dumps(value, default=convert)


def _ask(replay: Replay, position: Position, chooser: Chooser) -> None:
    """Ask every question again, in an order that differs from the library's.

    Raises:
        ValueError: If an answer is different. The text names the method.
    """
    match = replay.side._match  # pyright: ignore[reportPrivateUsage]  # reason: the check must ask the game's own object
    if match is None:
        return

    def compare(name: str, new: object, old: object) -> None:
        if _text(new) != _text(old):
            message = f"{name}() gave another answer when it was asked again"
            raise ValueError(message)

    try:
        first = match.outcome()
    except (Exception, SystemExit):  # noqa: BLE001  # reason: the check `score` reports a game without a result
        first = None
    if first is not None:
        compare("outcome", match.outcome(), first)
    # Only the players who must act may be asked about, and nobody at the end.
    for request in reversed(position.requests):
        seat = request.seat
        for rule in request.legal:
            if rule.free:
                action = mutate({"kind": rule.kind}, request.observation, chooser)
                try:
                    reason = match.refuse(seat, deepcopy(action))
                except (Exception, SystemExit):  # noqa: BLE001, S112  # reason: the check `refuse` reports this
                    continue
                compare("refuse", match.refuse(seat, action), reason)
        compare("default_action", match.default_action(seat), request.default)
        compare("legal", [match.legal(seat)], [request.legal])
        compare("observe", match.observe(seat), request.observation)
    compare("state", match.state(), position.state)
    compare("is_over", match.is_over(), position.over)
    if not position.over:
        compare(
            "to_act",
            sorted(match.to_act().items()),
            [(request.seat, request.phase) for request in position.requests],
        )
    if match.rng.take_record() or any(match.take_messages()):
        message = "a question drew a random value, or called emit or debug"
        raise ValueError(message)


_NOT_QUIET = "only setup and apply"
"""How the message of `GameSide` starts when a question draws a random value or emits an event."""

_QUESTIONS = (
    "Only setup() and apply() may change the match, draw random values, or call emit or debug. "
    "The other methods may be called at any time and more than once."
)


def questions(match: Matches, chooser: Chooser) -> int:
    """Extra questions get the same answers, and change nothing that follows."""
    table = match()
    asked = Replay(table)
    left = iter(table.positions)
    while asked.left:
        positions = is_position(asked.table.log[asked.sent][0])
        try:
            same = asked.same()
        except GameError as error:
            message = f"The match failed after extra questions: {error}. {_QUESTIONS}"
            raise BrokenError(message, asked.steps()) from error
        if not same:
            message = f"The match went differently after extra questions. {_QUESTIONS}"
            raise BrokenError(message, asked.steps())
        if positions:
            try:
                _ask(asked, next(left), chooser)
            except (Exception, SystemExit) as error:
                message = f"Asking again went wrong: {error}. {_QUESTIONS}"
                raise BrokenError(message, asked.steps()) from error
    return 1


def refuse(subject: Subject, chooser: Chooser, failed: list[BrokenError]) -> int:
    """For a free rule, any JSON is either refused with a reason or applied.

    Args:
        subject: The game.
        chooser: Makes the choices.
        failed: Gets a match that failed for another reason.

    Returns:
        How many actions were tried.
    """
    table = subject.table(chooser)
    count = 0
    # With a player, the later parts of a match are worth the time.
    most = _REFUSE_STEPS if subject.player is None else subject.most_steps
    table.start()
    while not table.position.over and len(table.replies) < most:
        replies: list[Reply] = []
        odd = False
        for request in table.position.requests:
            action = choose_action(table, request, chooser)
            sensible = table.by_player
            free = [rule.kind for rule in request.legal if rule.free]
            for _ in range(1 + chooser.below(4) if free else 0):
                base = base_action(table, request, chooser.one(free), chooser)
                tried = mutate(base, request.observation, chooser)
                subject.seen.add("free")
                note = f"then refuse({request.seat}, {json.dumps(tried)})"
                try:
                    reason = table.refusal(request.seat, tried)
                except GameError as error:
                    message = (
                        f"refuse() failed on an action that a bot could send: {error}. "
                        "Check the type of each field before you use it."
                    )
                    raise BrokenError(message, table.steps(note)) from error
                count += 1
                if reason is None:
                    # An odd action in place of each sensible one would soon end the match.
                    action = action if sensible else tried
                    accept(table, request, tried)
            odd = odd or any(rule == action["kind"] for rule in free)
            replies.append(Reply(seat=request.seat, action=action))
        try:
            table.step(replies)
        except GameError as error:
            if not odd:
                failed.append(wrong_answer(table, error))
                raise
            message = (
                f"The game failed after an action that refuse() allowed: {error}. If the action is "
                "the reason, refuse it or make apply() accept it."
            )
            raise BrokenError(message, table.steps()) from error
    return count


def ends(subject: Subject, chooser: Chooser, left: list[int], failed: list[BrokenError]) -> int:
    """A whole match of random legal actions ends in time.

    Args:
        subject: The game.
        chooser: Makes the choices.
        left: How many steps this check may still play, and how many it had at the start.
        failed: Gets a match that failed, which the check `answers` may not have reached.

    Returns:
        1 if the match was played to its end.
    """
    most = subject.about.max_steps
    # The first match may be longer than all the others together.
    allowed = min(most, _LONGEST if left[0] == left[1] else max(left[0], 0))
    table = subject.table(chooser)
    try:
        for _ in play(table, chooser, allowed):
            pass
    except GameError as error:
        failed.append(wrong_answer(table, error))
        raise
    finally:
        left[0] -= len(table.replies)
    if table.position.over:
        return 1
    if allowed == _LONGEST:
        message = f"a whole match has more than {_LONGEST} steps. Test it with shorter settings"
        raise StuckError(message)
    if allowed < most:
        return 0
    moves = "random legal actions" if subject.player is None else "legal actions"
    message = (
        f"A match of {moves} was not over after {most} steps, which is max_steps. "
        "Give the game a rule that ends it, or raise max_steps if long matches are normal."
    )
    raise BrokenError(message, table.steps())


def _check_score(table: Table) -> None:
    """Check the result of the position as it stands."""
    try:
        table.score()
    except GameError:
        # Earlier results may have disturbed the match, so ask a new one once, as the runner does.
        again = table.subject.again(table.steps())
        if again.position.over:
            return
        try:
            again.stop()
        except GameError as error:
            message = (
                f"The game gave no valid result when the match was stopped here: {error}. "
                "outcome() must score the position as it stands, at any time after setup()."
            )
            raise BrokenError(message, table.steps("then stop the match")) from error


def score(subject: Subject, chooser: Chooser) -> int:
    """Stopping gives a valid result after any step."""
    table = subject.table(chooser)
    count = 0
    for position in play(table, chooser):
        if not position.over:
            _check_score(table)
            count += 1
    return count


def forfeits(subject: Subject, chooser: Chooser, usual: int, failed: list[BrokenError]) -> int:
    """The game goes on to its end when players forfeit, and with every fault if it handles them.

    Args:
        subject: The game.
        chooser: Makes the choices.
        usual: How many steps a match usually has.
        failed: Gets a match that failed before anybody left.

    Returns:
        1 if a player forfeited or had a fault.
    """
    table = subject.table(chooser)
    failures = Failures(subject, chooser, usual)
    most = subject.about.max_steps
    try:
        for position in play(table, chooser, most, failures):
            # The result of a long match is not checked after every step, which would take long.
            if failures.used and not position.over and len(table.replies) < subject.most_steps:
                _check_score(table)
    except GameError as error:
        if not failures.used:
            failed.append(wrong_answer(table, error))
            raise
        message = (
            f"The game failed in a match in which a player had forfeited or had a fault: {error}. "
            "If that is the reason: apply() must deal with turn.forfeits, and with turn.faults if "
            "handles_faults is set, and to_act() must leave out a player who forfeited."
        )
        raise BrokenError(message, table.steps()) from error
    if failures.used and not table.position.over:
        message = (
            f"After a forfeit or a fault, the match was not over after {most} steps, which is "
            "max_steps. Make sure that the game ends without the players who left."
        )
        raise BrokenError(message, table.steps())
    return int(failures.used)


def separate(match: Matches, chooser: Chooser) -> int:
    """Matches that take turns give the same bytes as matches alone."""
    turns = [Replay(match()) for _ in range(2 + chooser.below(2))]
    while left := [replay for replay in turns if replay.left]:
        replay = chooser.one(left)
        trouble = ""
        try:
            if replay.same():
                continue
        except GameError as error:
            trouble = f" It failed: {error}."
        # A game that never does the same twice breaks another rule, and says nothing here.
        single = Replay(replay.table)
        while single.sent < replay.sent:
            if not single.same():
                message = "a match alone does not go the same way twice"
                raise GameError(message)
        others = [str(other.steps()) for other in turns if other is not replay and other.sent]
        message = (
            f"A match went differently when another match took turns with it.{trouble} Keep "
            "everything about a match in self, and nothing in global variables or class attributes."
        )
        raise BrokenError(message, replay.steps("\n".join(["taking turns with:", *others])))
    return 1


def _check_speed(table: Table) -> None:
    """Check the time of the last step."""
    subject = table.subject
    most = subject.about.max_step_ms
    took = table.times_ms[-1]
    if took > most or took > max(subject.slowest_ms, _NOTABLE_MS):
        # The computer may have been busy, so the step gets a second chance.
        took = min(took, subject.again(table.steps()).times_ms[-1])
    subject.slowest_ms = max(subject.slowest_ms, took)
    if took > most:
        message = (
            f"A step took {took:.0f} ms, and max_step_ms is {most}. Make apply() and the "
            "questions faster, or raise max_step_ms."
        )
        raise BrokenError(message, table.steps())


def speed(subject: Subject, chooser: Chooser) -> int:
    """No step takes longer than `max_step_ms`."""
    table = subject.table(chooser)
    for _ in play(table, chooser):
        _check_speed(table)
    return 1
