"""The checks on hidden information, which compare two matches that differ in one thing.

It is a random draw, or an action of one player, which can be a secret from the others.
"""

import json
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, replace
from typing import Literal, final

from pydantic import JsonValue

from ergodiac.core.boundary import GameError, Position, Refuse, Request, Step
from ergodiac.core.hidden import mask
from ergodiac.core.legal import violation
from ergodiac.core.models import JsonObject
from ergodiac.core.replay import DrawRecord
from ergodiac.engine.check.choose import Chooser, listed_action, mutate
from ergodiac.engine.check.draws import Change, changed_rng, options
from ergodiac.engine.check.table import STOP, BrokenError, Replay, Table, is_position, send

__all__ = ["Rule", "pairs"]

type Rule = Literal["secrets", "markers"]

# Many changes can be seen by every player at once, and then the pair shows nothing.
_TRIES = 8
# The answer of `refuse` for a legal action.
_ALLOWED = b'{"reason":null}'
# How many changed actions of a free rule are tried in one match, to find a legal one.
_CHANGES = 6
# How far from an end of a shuffled deck counts as near.
_NEAR = 8


@final
@dataclass(slots=True)
class _Player:
    """What is known of one player while the two matches are compared.

    Attributes:
        rule: The rule that is being tested.
        seat: The player.
        same: Whether the matches are still the same to the player, in the way the rule allows.
        early: The step at which the state first showed something that the player has not been told.
    """

    rule: Rule
    seat: int
    same: bool = True
    early: int | None = None


@final
@dataclass(frozen=True, slots=True)
class _Swap:
    """Another action for one player.

    Attributes:
        step: The number of the step, from 0.
        seat: The player.
        actions: What they could do instead. The first legal one counts.
        free: Whether only the game can say which are legal.
    """

    step: int
    seat: int
    actions: tuple[JsonObject, ...]
    free: bool


@final
@dataclass(frozen=True, slots=True)
class _View:
    """What one player learns from a position, written down.

    Attributes:
        state: The state as the player may see it.
        asked: Whether they are asked to act.
        question: The question, without the default action.
        default: The default action, which the request names.
        events: The events, and the reason and details of the result, which are published.
        score: Their own score at the end. It may depend on secrets, and it tells them something.
    """

    state: str
    asked: bool
    question: str
    default: str
    events: str
    score: float | None


def _view(position: Position, seat: int) -> _View:
    asked = False
    question: list[JsonValue] = []
    default: JsonValue = None
    for request in position.requests:
        if request.seat == seat:
            rules: list[JsonValue] = [rule.model_dump(mode="json") for rule in request.legal]
            asked = True
            question = [request.phase, request.observation, rules]
            default = request.default
    events: list[JsonValue] = [
        [event.kind, mask(event.payload, seat)]
        for event in position.events
        if event.visible_to is None or seat in event.visible_to
    ]
    if position.outcome is not None:
        events.append(["the result", position.outcome.reason, position.outcome.detail])
    return _View(
        state=json.dumps(mask(position.state, seat)),
        asked=asked,
        question=json.dumps(question),
        default=json.dumps(default),
        events=json.dumps(events),
        score=None if position.outcome is None else position.outcome.scores[seat],
    )


def _hidden(value: JsonValue) -> Iterator[str]:
    if isinstance(value, dict):
        if value.keys() == {"$hidden"}:
            yield json.dumps(value)
        else:
            for item in value.values():
                yield from _hidden(item)
    elif isinstance(value, list):
        for item in value:
            yield from _hidden(item)


def _describe(draw: DrawRecord, new: DrawRecord | None) -> str:
    def short(value: object) -> str:
        text = str(value)
        return text if len(text) <= 200 else f"{text[:200]}..."  # noqa: PLR2004  # reason: about two lines of a report

    changed = "" if new is None else f" from {short(draw.value)} to {short(new.value)}"
    return f"change the {draw.op} in the stream {draw.stream!r}{changed}"


@final
class _Pair:
    """Two matches that are the same but for one draw or one action."""

    def __init__(
        self,
        rules: Sequence[Rule],
        original: Table,
        change: Change | _Swap,
        views: dict[tuple[int, int], _View],
    ) -> None:
        self.original = original
        # What the players learn in the first match, by position and player. All its pairs use it.
        self.views = views
        self.subject = original.subject
        if isinstance(change, Change):
            self.replay = Replay(original, lambda seed: changed_rng(seed, change))
        else:
            self.replay = Replay(original)
        self.change = change
        # A player knows their own action, so a match with another one is not the same to them.
        knows = change.seat if isinstance(change, _Swap) else None
        self.players = [
            _Player(rule, seat, same=seat != knows)
            for rule in rules
            for seat in range(original.players)
        ]
        self.counted: set[Rule] = set()
        self.positions: list[Position] = []
        # The other action, once it is known to be legal.
        self.swapped: JsonObject | None = None
        # The action about which `refuse` is being asked.
        self.asking = ""

    def run(self, failed: list[BrokenError]) -> set[Rule]:
        """Play and compare the two matches, for as long as they are the same to some player.

        Args:
            failed: Gets the second match, if the game fails in it.

        Returns:
            The rules that the pair tested.

        Raises:
            BrokenError: If the game broke the rule.
        """
        try:
            for command, answer in self.original.log:
                if command == STOP:
                    # The answer does not matter, but the question may have changed the first match.
                    self.replay.sent += 1
                    _ = send(self.replay.side, command)
                    continue
                if not is_position(command):
                    if not self._same_reason(command, answer):
                        break
                    continue
                if self.positions and not self._can_go_on():
                    break
                sent = self._swap(command) if self._is_swap() else command
                if sent is None:
                    break
                self.replay.sent += 1
                changed = send(self.replay.side, sent)
                self._add(changed, same=changed == answer)
                if not any(player.same for player in self.players):
                    break
        except GameError as error:
            message = f"The game sent a wrong answer or failed: {error}."
            failed.append(BrokenError(message, self.replay.steps(self._note())))
        return self.counted

    def _is_swap(self) -> bool:
        """Whether the next step is the one in which a player does something else."""
        return isinstance(self.change, _Swap) and len(self.positions) == self.change.step + 1

    def _swap(self, command: bytes) -> bytes | None:
        """Put another legal action into the command, if there is one."""
        change = self.change
        if not isinstance(change, _Swap):
            return None
        legal = next(r.legal for r in self.positions[-1].requests if r.seat == change.seat)
        for action in change.actions:
            if not change.free or (
                violation(action, legal) is None and self._refuse(change.seat, action) == _ALLOWED
            ):
                self.swapped = action
                break
        else:
            return None
        if change.free:
            self.subject.seen.add("swapped")
        replies = [
            reply.model_copy(update={"action": self.swapped})
            if reply.seat == change.seat
            else reply
            for reply in Step.model_validate_json(command).replies
        ]
        return Step(replies=tuple(replies)).model_dump_json().encode()

    def _refuse(self, seat: int, action: JsonObject) -> bytes:
        """Ask the second match about an action."""
        self.asking = f"; then refuse({seat}, {json.dumps(action)})"
        command = Refuse(seat=seat, action=action).model_dump_json().encode()
        answer = send(self.replay.side, command)
        self.asking = ""
        return answer

    def _add(self, changed: bytes, *, same: bool) -> None:
        """Compare the next position of the two matches."""
        old = self.original.positions[len(self.positions)]
        new = old if same else Position.model_validate_json(changed)
        self.positions.append(new)
        # Most positions before the changed draw are the same, and need no work.
        if not same or any(player.early is not None for player in self.players):
            self._compare(old, new)

    def _can_go_on(self) -> bool:
        """Whether the same players can do the same actions in both matches."""
        number = len(self.positions) - 1
        old, new = self.original.positions[number], self.positions[number]
        if old is new:
            return True
        defaults = {request.seat: request.default for request in old.requests}
        requests = {request.seat: request for request in new.requests}
        if new.over or requests.keys() != defaults.keys():
            return False
        return all(
            reply.action is None
            or self._is_legal(requests[reply.seat], reply.action, defaults[reply.seat])
            for reply in self.original.replies[number]
        )

    def _is_legal(self, request: Request, action: JsonObject, default: JsonObject | None) -> bool:
        """Whether an action of the first match is also legal in the second one.

        Args:
            request: What the player is asked in the second match.
            action: Their action in the first match.
            default: Their default action in the first match.
        """
        if violation(action, request.legal) is not None:
            return False
        free = any(rule.free and rule.kind == action["kind"] for rule in request.legal)
        if not free or action != default or action == request.default:
            # The first match asked `refuse` about any other action, and the second one agreed.
            return True
        return self._refuse(request.seat, action) == _ALLOWED

    def _same_reason(self, command: bytes, answer: bytes) -> bool:
        """Compare the answers of `refuse`.

        Returns:
            Whether both matches allow the action, or both refuse it.
        """
        question = Refuse.model_validate_json(command)
        seat = question.seat
        if all(request.seat != seat for request in self.positions[-1].requests):
            return False
        self.replay.sent += 1
        changed = self._refuse(seat, question.action)
        if changed == answer:
            return True
        for player in self.players:
            if player.rule == "secrets" and player.seat == seat and player.same:
                action = json.dumps(question.action)
                what = f"refuse() answers {action} with {answer.decode()} and {changed.decode()}"
                self._fail(player, what)
        return _ALLOWED not in {changed, answer}

    def _compare(self, old: Position, new: Position) -> None:
        differ = old.state != new.state
        moved = differ and list(_hidden(old.state)) != list(_hidden(new.state))
        if moved:
            self.subject.seen.add("moved")
        number = len(self.positions) - 1
        changed: dict[int, _View] = {}
        for player in self.players:
            if not player.same:
                continue
            seat = player.seat
            a = self.views.get((number, seat))
            if a is None:
                a = self.views[number, seat] = _view(old, seat)
            b = changed.get(seat)
            if b is None:
                b = changed[seat] = a if old is new else _view(new, seat)
            shown = a.state == b.state
            if player.rule == "markers":
                player.same = replace(a, state="") == replace(b, state="")
                if player.same:
                    self._compare_state(player, shown=shown, asked=a.asked, over=old.over)
                    if differ and (a.asked or old.over):
                        self.counted.add(player.rule)
            elif not shown or (not moved and replace(a, score=None) != replace(b, score=None)):
                # Or nothing that is hidden differs, so they were told of something public.
                player.same = False
            else:
                self._compare_told(player, a, b)
                if differ and (a.asked or a.events != "[]"):
                    self.counted.add(player.rule)

    def _compare_told(self, player: _Player, a: _View, b: _View) -> None:
        """Compare what a player is told in two matches in which the state is the same to them."""
        if a.events != b.events:
            self._fail(player, f"the events are {a.events} and {b.events}")
        if a.asked != b.asked:
            self._fail(player, "they are asked to act in only one of the two")
        if a.question != b.question:
            self._fail(player, f"the request is {a.question} and {b.question}")
        if a.default != b.default:
            self._fail(player, f"the default action is {a.default} and {b.default}")

    def _compare_state(self, player: _Player, *, shown: bool, asked: bool, over: bool) -> None:
        """Compare what the state shows to a player who was told the same in both matches.

        A player often learns something only when it is their turn, such as their own cards. So a
        difference matters when they are asked, or if it appears at the end of the match.
        """
        first = player.early is None
        if not shown and first:
            player.early = len(self.positions) - 1
        if player.early is not None and (asked or (over and first)):
            when = f"after step {player.early}" if player.early else "at the start"
            self._fail(player, f"the state differs for the player {when}")

    def _fail(self, player: _Player, what: str) -> None:
        seat = player.seat
        if player.rule == "secrets":
            message = (
                f"Player {seat} is told something that the state hides from them. In two matches "
                f"that look the same to them in the state, {what}. If the player may know it, "
                "also show it to them in state(), such as the card that was just played. If not, "
                "leave it out of to_act(), observe(), legal(), default_action(), refuse(), events "
                "and the result."
            )
        else:
            message = (
                f"state() shows player {seat} something that the game has not told them. In two "
                f"matches in which they were told the same, {what}. Put hidden() around it, or "
                "tell the player in observe() or with emit(). After the last step, only emit() "
                "tells them anything."
            )
        raise BrokenError(message, self.replay.steps(self._note()), player.rule)

    def _note(self) -> str:
        return self._changed() + self.asking

    def _changed(self) -> str:
        if isinstance(self.change, _Swap):
            seat, step = self.change.seat, self.change.step + 1
            if self.swapped is None:
                return f"player {seat} is about to send another action in step {step}"
            action = json.dumps(self.swapped)
            return f"in one of two matches, player {seat} sends {action} in step {step}"
        number = self.change.draw
        old = [draw for position in self.original.positions for draw in position.draws]
        new = [draw for position in self.positions for draw in position.draws]
        what = _describe(old[number], new[number] if number < len(new) else None)
        return f"in one of two matches, {what}. It is draw {number + 1} of the match"


def _swap(original: Table, chooser: Chooser) -> _Swap | None:
    """Choose a player and other actions for them."""
    # A fault or a forfeit is public, so to change one says nothing about secrets.
    acted = [
        (step, reply.seat)
        for step, replies in enumerate(original.replies)
        for reply in replies
        if reply.action is not None
    ]
    if not acted:
        return None
    step, seat = chooser.one(acted)
    request = next(r for r in original.positions[step].requests if r.seat == seat)
    rule = chooser.one(request.legal)
    if not rule.free:
        return _Swap(step, seat, (listed_action(rule, chooser),), free=False)
    # Start from actions that were legal at some time, because most changes to them are not.
    known = [
        action
        for action in (
            *(reply.action for replies in original.replies for reply in replies),
            *original.subject.examples,
            *original.accepted.values(),
        )
        if action is not None and action["kind"] == rule.kind
    ] or [{"kind": rule.kind}]
    changed = [mutate(chooser.one(known), request.observation, chooser) for _ in range(_CHANGES)]
    actions = [chooser.one(known), *changed]
    return _Swap(step, seat, tuple(actions), free=True)


def _place(draw: DrawRecord, chooser: Chooser) -> int:
    """Choose which value of a draw to change.

    Games deal from an end of a shuffled deck, so half of the choices are near one.
    """
    size = {"shuffle": 0, "sample": 1}.get(draw.op)
    if size is None or chooser.below(2):
        return chooser.below(1 << 16)
    last = draw.args[size] - 1
    near = min(last, chooser.below(_NEAR))
    return last - near if chooser.below(2) else near


def _which(draws: Sequence[DrawRecord], usable: Sequence[int], chooser: Chooser) -> int:
    """Choose which draw of a long match to change.

    A long match can have one deal of hidden cards and a hundred open rolls. So half of the choices
    take the stream first, and then one of its draws.
    """
    if chooser.below(2):
        return chooser.one(usable)
    stream = chooser.one(list(dict.fromkeys(draws[number].stream for number in usable)))
    return chooser.one([number for number in usable if draws[number].stream == stream])


def pairs(
    rules: Sequence[Rule],
    match: Callable[[], Table],
    chooser: Chooser,
    failed: list[BrokenError],
    tally: dict[str, int] | None = None,
) -> int:
    """Take a match, change one draw or one action, and compare what a player sees.

    Args:
        rules: Which of the two rules to test.
        match: Gives a match that has been played.
        chooser: Makes the choices.
        failed: Gets the matches in which the game fails after a change.
        tally: Counts the pairs of matches that tested each rule.

    Returns:
        1 if some pair of matches tested a rule.
    """
    original = match()
    draws = [draw for position in original.positions for draw in position.draws]
    usable = [number for number, draw in enumerate(draws) if options(draw) > 0]
    counted: set[Rule] = set()
    hides = any(any(_hidden(position.state)) for position in original.positions)
    # Without hidden values, one change says as much as several.
    views: dict[tuple[int, int], _View] = {}
    for _ in range(_TRIES if hides else 1):
        change = _swap(original, chooser) if not usable or chooser.below(3) == 0 else None
        if change is None and usable:
            by_stream = original.subject.player is not None
            number = _which(draws, usable, chooser) if by_stream else chooser.one(usable)
            change = Change(number, _place(draws[number], chooser), chooser.below(1 << 16))
        if change is not None:
            counted |= _Pair(rules, original, change, views).run(failed)
    if tally is not None:
        for rule in counted:
            tally[rule] += 1
    return int(bool(counted))
