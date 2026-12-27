"""The match loop: it asks the bots, decides what their failures mean, and writes the replay."""

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import BinaryIO, cast, final

from ergodiac.core.boundary import GameError, Host, Position, RefuseError, Reply, Request
from ergodiac.core.clock import ClockRecord
from ergodiac.core.hidden import mask
from ergodiac.core.messages import PROTOCOL, Act, End, EventItem, GameInfo, Hello, encode
from ergodiac.core.models import JsonObject
from ergodiac.core.outcome import Outcome
from ergodiac.core.replay import (
    ActionRecord,
    BotRecord,
    EventRecord,
    Fault,
    GameRecord,
    Header,
    RandomRecord,
    ReplayError,
    RequestRecord,
    Result,
    Seeds,
    Step,
)
from ergodiac.core.replay_file import ReplayWriter
from ergodiac.core.seeds import MasterSeed
from ergodiac.engine.match.player import Answer, MachineError, Player
from ergodiac.engine.match.room import Room
from ergodiac.engine.match.settings import MatchSettings
from ergodiac.engine.supervisor.facts import Supervisor
from ergodiac.engine.version import __version__

__all__ = ["GRACE_MS", "MatchReport", "play_match"]

GRACE_MS = 1000
"""How long the bots may take to exit after the end."""

_MS = 1_000_000
_PATIENCE = 5 * _MS
# How many actions that the game could not judge get a note, and how long a note may be. A bot can
# cause them without end, and they must fit into the result.
_MAX_UNJUDGED = 50
_MAX_NOTE = 300
# A game that waits, and so uses little processor time, may take this many times its limit.
_WAITING = 10


@final
@dataclass(frozen=True, slots=True)
class MatchReport:
    """What the organiser learns about a match, besides the replay.

    Attributes:
        result: How the match ended.
        steps: How many steps were played after the deal.
        names: What each bot calls itself, or None if it did not say. The text is untrusted.
        logs: What each bot wrote to standard error. It is for the bot's author, and untrusted.
    """

    result: Result
    steps: int
    names: tuple[str | None, ...]
    logs: tuple[bytes, ...] = field(repr=False)


def play_match(
    settings: MatchSettings,
    host: Host,
    supervisor: Supervisor,
    file: BinaryIO,
    *,
    seed: MasterSeed | None = None,
) -> MatchReport:
    """Play one match, and write its replay.

    Args:
        settings: The settings of the match.
        host: The game, which has not started.
        supervisor: The bots, which have not started.
        file: An empty binary file for the replay. It is closed at the end.
        seed: The master seed. If it is left out, a new secret one is used.

    Returns:
        The result. A match that is void has no scores.

    Raises:
        ValueError: If the settings do not fit the game, `cpu_time` is asked for, or a ranked match
            does not have every protection.
        OSError: If the replay cannot be written.
    """
    about = host.description
    players = len(settings.bots)
    if not about.min_players <= players <= about.max_players:
        message = f"{about.name} is for {about.min_players} to {about.max_players} players"
        raise ValueError(message)
    if settings.clock.mode != "wall_clock":
        message = "a match can only use wall_clock for now"
        raise ValueError(message)
    if settings.ranked and (missing := supervisor.protections.missing()):
        message = f"a ranked match needs more protection. Missing: {', '.join(missing)}"
        raise ValueError(message)
    match = _Match(settings, host, supervisor, seed or MasterSeed.generate())
    return match.play(file)


def _seats(numbers: Sequence[int]) -> str:
    return ", ".join(map(str, numbers))


@final
class _Match:
    def __init__(
        self, settings: MatchSettings, host: Host, supervisor: Supervisor, seed: MasterSeed
    ) -> None:
        self._settings = settings
        self._host = host
        self._about = host.description
        self._supervisor = supervisor
        self._seed = seed
        self._players: list[Player] = []
        self._faults: list[Fault] = []
        self._notes: list[str] = []
        self._unjudged = 0
        self._notices: dict[int, EventItem] = {}
        self._stopped: str | None = None
        self._sent: tuple[ActionRecord, ...] = ()
        self._step = -1

    # From the start to the end.

    def play(self, file: BinaryIO) -> MatchReport:
        header = self._header()
        hellos = [self._hello(seat) for seat in range(len(self._settings.bots))]
        with ReplayWriter(file, header) as writer:
            room = Room(writer, len(self._settings.bots), self._about.max_bytes)
            outcome: Outcome | None = None
            last: tuple[ActionRecord, ...] | None = None
            try:
                if self._greet(hellos):
                    outcome = self._play_steps(writer, room)
            except GameError as error:
                last = self._sent
                self._faults.append(self._blameless("game_error"))
                self._note(f"the game failed: {error}")
                if seats := [record.seat for record in last if record.status == "ok"]:
                    self._note(f"it had just been sent the action of: {_seats(seats)}")
            except (MachineError, ReplayError) as error:
                self._faults.append(self._blameless("host_fault"))
                self._note(str(error))
            finally:
                self._say_goodbye(outcome)
            if (more := self._unjudged - _MAX_UNJUDGED) > 0:
                self._note(f"the game could not judge {more} more actions")
            result = Result(
                status="void" if outcome is None else "completed",
                outcome=outcome,
                faults=tuple(self._faults),
                notes=tuple(self._notes),
                stopped=self._stopped,
                last_actions=last,
            )
            result = self._finish(writer, result)
        return MatchReport(
            result,
            max(self._step, 0),
            tuple(player.name for player in self._players),
            tuple(player.take_log() for player in self._players),
        )

    def _note(self, text: str) -> None:
        self._notes.append(text if len(text) <= _MAX_NOTE else f"{text[: _MAX_NOTE - 3]}...")

    def _finish(self, writer: ReplayWriter, result: Result) -> Result:
        """Write the end of the replay, and return the result that it holds."""
        seeds = Seeds(master_seed=self._seed.hex)
        try:
            writer.finish(result, seeds)
        except ReplayError as error:
            # Nothing of it was written. A match must have an end that somebody can look into.
            self._faults.append(self._blameless("host_fault"))
            note = f"the result cannot be written: {error}"
            result = Result(status="void", outcome=None, faults=tuple(self._faults), notes=(note,))
            writer.finish(result, seeds)
        return result

    def _header(self) -> Header:
        settings, about, seed = self._settings, self._about, self._seed.game_seed()
        return Header(
            match_id=settings.match_id,
            created_at=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            engine_version=__version__,
            protocol=PROTOCOL,
            game=GameRecord(
                name=about.name,
                version=settings.game_version,
                rules_version=about.rules_version,
                package_hash=settings.package_hash,
            ),
            config=about.config,
            players=tuple(
                BotRecord(name=bot.name, version_hash=bot.version_hash) for bot in settings.bots
            ),
            clock=ClockRecord.of(settings.clock),
            random=RandomRecord(algorithm=seed.algorithm, algorithm_version=seed.algorithm_version),
            ranked=settings.ranked,
            parallel_matches=settings.parallel_matches,
            pinned=self._supervisor.protections.own_core,
            supervisor=self._supervisor.report,
        )

    def _hello(self, seat: int) -> bytes:
        settings, about = self._settings, self._about
        hello = Hello(
            protocol=PROTOCOL,
            match_id=settings.match_id,
            game=GameInfo(
                name=about.name, version=settings.game_version, rules_version=about.rules_version
            ),
            seat=seat,
            players=len(settings.bots),
            seed=self._seed.bot_seed(seat),
            config=about.config,
            clock=ClockRecord.of(settings.clock),
            observation=settings.observation,
            paused=not about.background_thinking,
            max_steps=about.max_steps,
            higher_score_wins=about.higher_score_wins,
        )
        return encode(hello)

    def _greet(self, hellos: Sequence[bytes]) -> bool:
        """Start the bots, and say whether every one of them is ready."""
        clock = self._settings.clock
        bots = self._supervisor.start()
        for bot, hello in zip(bots, hellos, strict=True):
            player = Player(bot, clock.bank_ms * _MS, pauses=not self._about.background_thinking)
            self._players.append(player)
            player.greet(hello)

        def look(seat: int) -> bool:
            result = self._players[seat].shake(clock.handshake_ms * _MS)
            if result is None:
                return False
            status, detail = result
            if status != "ok":
                failed[seat] = Fault(seat=seat, code=status), f"player {seat}: {detail}"
            return True

        failed: dict[int, tuple[Fault, str]] = {}
        deadlines = {seat: bot.started + clock.handshake_ms * _MS for seat, bot in enumerate(bots)}
        self._wait_for(deadlines, look)
        for _, (fault, note) in sorted(failed.items()):
            self._faults.append(fault)
            self._note(f"a bot did not start: {note}")
        return not failed

    def _wait_for(self, deadlines: dict[int, int], look: Callable[[int], bool]) -> None:
        """Look at several players until each is done.

        Args:
            deadlines: The players, and the time at which each will be done in any case.
            look: Reads what a player wrote, and says whether the player is done.
        """
        supervisor, left = self._supervisor, dict(deadlines)
        while left:
            seen = supervisor.changes()
            for seat in list(left):
                if look(seat):
                    del left[seat]
            if left:
                # After a deadline, the reason for the end of a bot may still be missing.
                until = max(min(left.values()), supervisor.now() + _PATIENCE)
                supervisor.wait(seen, until)

    def _say_goodbye(self, outcome: Outcome | None) -> None:
        for seat, player in enumerate(self._players):
            if outcome is not None:
                end = End(
                    score=outcome.scores[seat],
                    rank=None if outcome.ranks is None else outcome.ranks[seat],
                    reason=outcome.reason,
                    forfeited=seat in outcome.forfeits,
                )
                player.say_goodbye(encode(end))
        _ = self._supervisor.stop(GRACE_MS)

    def _blameless(self, code: str) -> Fault:
        return Fault(seat=None, code=code, step=None if self._step < 0 else self._step)

    # The steps.

    def _play_steps(self, writer: ReplayWriter, room: Room) -> Outcome:
        seed = self._seed.game_seed()
        position = self._timed(lambda: self._host.start(len(self._players), seed))
        while True:
            self._step += 1
            numbers = {seat: self._players[seat].number() for seat in _asked(position)}
            writer.write(self._record(position, numbers))
            room.add(self._sent)
            self._sent = ()  # If the game fails now, these are not what it was sent last.
            self._tell(position)
            if position.outcome is not None:
                return position.outcome
            if self._step == self._about.max_steps:
                self._stopped = "step_limit"
            elif not room.has_step(position.requests):
                self._stopped = "replay_full"
            if self._stopped is not None:
                return self._timed(self._host.stop)
            answers = self._ask(position, numbers)
            replies: list[Reply] = []
            records: list[ActionRecord] = []
            for request in position.requests:
                answer = self._check(request, answers[request.seat], room, len(numbers))
                reply, record = self._judge(request, answer, numbers[request.seat])
                replies.append(reply)
                records.append(record)
            self._sent = tuple(records)
            position = self._timed(lambda replies=replies: self._host.step(replies))

    def _timed[T](self, call: Callable[[], T]) -> T:
        """Let the game do something, and check how long it takes."""
        answer, slow = self._measured(call)
        if slow:
            raise GameError(slow)
        return answer

    def _measured[T](self, call: Callable[[], T]) -> tuple[T, str]:
        limit = self._about.max_step_ms * _MS
        began, computing = time.perf_counter_ns(), time.thread_time_ns()
        answer = call()
        used, passed = time.thread_time_ns() - computing, time.perf_counter_ns() - began
        # A busy machine is not the game's fault, so mostly the processor time counts.
        if used <= limit and passed <= _WAITING * limit:
            return answer, ""
        took = f"{used // _MS} ms of processor time, and {passed // _MS} ms in all"
        return answer, f"it took {took}. Its max_step_ms is {self._about.max_step_ms}"

    def _record(self, position: Position, numbers: dict[int, int]) -> Step:
        return Step(
            step=self._step,
            actions=self._sent,
            events=tuple(
                EventRecord(kind=event.kind, payload=event.payload, visible_to=event.visible_to)
                for event in position.events
            ),
            draws=position.draws,
            state=position.state,
            requests=tuple(
                RequestRecord(
                    request_id=numbers[request.seat],
                    seat=request.seat,
                    phase=request.phase,
                    legal=request.legal,
                )
                for request in position.requests
            ),
            over=position.over,
            debug=[*position.debug] or None,
        )

    def _tell(self, position: Position) -> None:
        """Send every player what happened, as they may see it."""
        for seat, player in enumerate(self._players):
            notice = self._notices.pop(seat, None)
            items = [] if notice is None else [notice]
            if self._settings.observation == "recent":
                items += [
                    EventItem(kind=event.kind, payload=_masked(event.payload, seat))
                    for event in position.events
                    if event.visible_to is None or seat in event.visible_to
                ]
            try:
                player.tell(tuple(items))
            except ValueError as error:
                message = f"an event cannot be sent: {error}"
                raise GameError(message) from None

    def _ask(self, position: Position, numbers: dict[int, int]) -> dict[int, Answer]:
        """Ask every player who must act, at the same moment, and wait for all of them."""
        allowance = self._settings.clock.per_move_ms
        lines: dict[int, bytes] = {}
        for request in position.requests:
            if not self._players[request.seat].running:
                continue
            act = Act(
                id=numbers[request.seat],
                step=self._step,
                phase=request.phase,
                observation=request.observation,
                legal=request.legal,
                time_ms=allowance,
                bank_ms=self._players[request.seat].bank_ms,
            )
            if request.default is not None:
                act = act.model_copy(update={"default": request.default})
            try:
                lines[request.seat] = encode(act)
            except ValueError as error:
                message = f"a request cannot be sent: {error}"
                raise GameError(message) from None

        gone = Answer("crash", code="crash", reason="the bot is not running")
        answers = {seat: gone for seat in numbers if seat not in lines}

        def look(seat: int) -> bool:
            answer = self._players[seat].collect()
            if answer is None:
                return False
            answers[seat] = answer
            return True

        for seat in lines:
            self._players[seat].wake()
        start = self._supervisor.now()
        for seat, line in lines.items():
            self._players[seat].ask(line, start, allowance * _MS)
        self._wait_for({seat: self._players[seat].deadline for seat in lines}, look)
        return answers

    def _check(self, request: Request, answer: Answer, room: Room, asked: int) -> Answer:
        """Check an action against the rules of the game."""
        if answer.action is None:
            return answer
        seat, action = request.seat, answer.action
        if not room.takes(seat, action, asked):
            code, reason = "too_large", "the actions take more room than a player has in a replay"
            return replace(answer, status="invalid", action=None, code=code, reason=reason)
        try:
            wrong, failure = self._measured(lambda: self._host.problem(seat, action))
        except RefuseError as error:
            wrong, failure = None, str(error)
        if failure:
            where = f"step {self._step}, player {seat}"
            self._unjudged += 1
            if self._unjudged <= _MAX_UNJUDGED:
                self._note(f"the game could not judge an action ({where}): {failure}")
            code, reason = "refused", "the game could not judge this action"
        elif wrong is not None:
            code, reason = wrong.code, wrong.reason
        else:
            return answer
        return replace(answer, status="invalid", action=None, code=code, reason=reason)

    def _judge(self, request: Request, answer: Answer, number: int) -> tuple[Reply, ActionRecord]:
        """Decide what the game is told about a request."""
        seat, status = request.seat, answer.status
        record = ActionRecord(
            seat=seat,
            request_id=number,
            status=status,
            action=answer.action,
            code=answer.code,
            reason=answer.reason,
            wall_ns=answer.wall_ns,
            cpu_ns=answer.cpu_ns,
        )
        if status == "ok":
            return Reply(seat=seat, action=answer.action), record
        if self._about.handles_faults:
            reply = Reply(seat=seat, fault=status, busy=answer.busy)
            record = record.model_copy(update={"busy": answer.busy or None})
        elif self._must_forfeit(request, answer):
            reply = Reply(seat=seat, forfeit=True)
            record = record.model_copy(update={"status": "forfeit", "code": status})
            self._faults.append(Fault(seat=seat, code=status, step=self._step))
        else:
            reply = Reply(seat=seat, action=request.default)
            record = record.model_copy(update={"action": request.default})
        self._notices[seat] = EventItem(
            kind="ergodiac.invalid",
            payload={
                "request_id": number,
                "code": status,
                "reason": answer.reason,
                "applied": record.action,
            },
        )
        return reply, record

    def _must_forfeit(self, request: Request, answer: Answer) -> bool:
        """Count a failure, and say whether the player is out."""
        player, settings = self._players[request.seat], self._settings
        # One slow answer also misses the requests after it, and must not count again for them.
        player.failures += not (answer.missed and answer.busy)
        return (
            answer.status in {"crash", "limit_exceeded"}
            or request.default is None
            or player.failures >= settings.failures
            or player.missed_in_a_row >= settings.missed_in_a_row
        )


def _asked(position: Position) -> list[int]:
    return [request.seat for request in position.requests]


def _masked(payload: JsonObject, seat: int) -> JsonObject:
    # The host refuses a payload that is a marker itself, so this is always an object.
    return cast("JsonObject", mask(payload, seat))
