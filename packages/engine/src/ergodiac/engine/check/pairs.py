"""The checks on hidden information, which compare two matches that differ in one random draw."""

import json
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import Literal, final

from pydantic import JsonValue

from ergodiac.core.boundary import GameError, Position, Refuse
from ergodiac.core.hidden import mask
from ergodiac.core.legal import violation
from ergodiac.core.replay import DrawRecord
from ergodiac.engine.check.choose import Chooser
from ergodiac.engine.check.draws import Change, changed_rng, options
from ergodiac.engine.check.table import STOP, BrokenError, Replay, Table, is_position, send

__all__ = ["Rule", "pairs"]

type Rule = Literal["secrets", "markers"]

# Many changes can be seen by every player at once, and then the pair shows nothing.
_TRIES = 8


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


def _told(position: Position, seat: int, rule: Rule) -> tuple[bool, str, str]:
    """Say whether a player was asked, and write down the question and the events.

    A player is not told the default action. But the runner may play it for them, so it must not
    depend on a secret.
    """
    asked: JsonValue = None
    for request in position.requests:
        if request.seat == seat:
            rules: list[JsonValue] = [rule.model_dump(mode="json") for rule in request.legal]
            asked = [request.phase, request.observation, rules]
            if rule == "secrets":
                asked.append(request.default)
    events: JsonValue = [
        [event.kind, mask(event.payload, seat)]
        for event in position.events
        if event.visible_to is None or seat in event.visible_to
    ]
    return asked is not None, json.dumps(asked), json.dumps(events)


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
    return f"in one of two matches, change the {draw.op} in the stream {draw.stream!r}{changed}"


@final
class _Pair:
    """Two matches with the same actions, and one different draw."""

    def __init__(self, rules: Sequence[Rule], original: Table, change: Change) -> None:
        self.original = original
        self.subject = original.subject
        self.replay = Replay(original, lambda seed: changed_rng(seed, change))
        self.change = change
        self.players = [_Player(rule, seat) for rule in rules for seat in range(original.players)]
        self.counted: set[Rule] = set()
        self.whole = False
        self.positions: list[Position] = []

    def run(self) -> set[Rule]:
        """Play and compare the two matches, for as long as they are the same to some player.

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
                self.replay.sent += 1
                changed = send(self.replay.side, command)
                self._add(changed, same=changed == answer)
                if not any(player.same for player in self.players):
                    break
        except GameError:
            pass  # The changed match failed. The other checks look for that.
        self.whole = len(self.positions) == len(self.original.positions) and any(
            player.same for player in self.players
        )
        return self.counted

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
        legal = {request.seat: request.legal for request in new.requests}
        if new.over or legal.keys() != {request.seat for request in old.requests}:
            return False
        return all(
            reply.action is None or violation(reply.action, legal[reply.seat]) is None
            for reply in self.original.replies[number]
        )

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
        changed = send(self.replay.side, command)
        if changed == answer:
            return True
        for player in self.players:
            if player.rule == "secrets" and player.seat == seat and player.same:
                action = json.dumps(question.action)
                what = f"refuse() answers {action} with {answer.decode()} and {changed.decode()}"
                self._fail(player, what)
        nothing = b'{"reason":null}'
        return nothing not in {changed, answer}

    def _compare(self, old: Position, new: Position) -> None:
        differ = old.state != new.state
        if differ and list(_hidden(old.state)) != list(_hidden(new.state)):
            self.subject.seen.add("moved")
        for player in self.players:
            if not player.same:
                continue
            seat = player.seat
            shown = json.dumps(mask(old.state, seat)) == json.dumps(mask(new.state, seat))
            asked, question, events = _told(old, seat, player.rule)
            asked_new, question_new, events_new = _told(new, seat, player.rule)
            if player.rule == "markers":
                player.same = (question, events) == (question_new, events_new)
                if player.same:
                    self._compare_state(player, shown=shown, asked=asked, over=old.over)
                    if differ and (asked or old.over):
                        self.counted.add(player.rule)
                continue
            player.same = shown
            if not shown:
                continue
            if events != events_new:
                self._fail(player, f"the events are {events} and {events_new}")
            if asked != asked_new:
                # Whose turn it is may be something that the state leaves out, but does not hide.
                player.same = False
            elif question != question_new:
                self._fail(player, f"the request is {question} and {question_new}")
            elif differ and (asked or events != "[]"):
                self.counted.add(player.rule)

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
                f"that look the same to them in the state, {what}. Leave the secret out of "
                "observe(), legal(), default_action(), refuse() and events. If the player may "
                "know it, show it to them in state()."
            )
        else:
            message = (
                f"state() shows player {seat} something that the game has not told them. In two "
                f"matches in which they were told the same, {what}. Put hidden() around it, or "
                "tell the player in observe() or with emit()."
            )
        raise BrokenError(message, self.replay.steps(self._note()))

    def _note(self) -> str:
        number = self.change.draw
        old = [draw for position in self.original.positions for draw in position.draws]
        new = [draw for position in self.positions for draw in position.draws]
        return _describe(old[number], new[number] if number < len(new) else None)


def pairs(
    rules: Sequence[Rule],
    match: Callable[[], Table],
    chooser: Chooser,
    tally: dict[str, int] | None = None,
) -> int:
    """Take a match, change one random draw, and compare what a player sees.

    Args:
        rules: Which of the two rules to test.
        match: Gives a match that has been played.
        chooser: Makes the choices.
        tally: Counts the pairs of matches that tested each rule.

    Returns:
        1 if some pair of matches tested a rule.
    """
    original = match()
    draws = [draw for position in original.positions for draw in position.draws]
    usable = [number for number, draw in enumerate(draws) if options(draw) > 0]
    if not usable:
        return 0
    counted: set[Rule] = set()
    hides = any(any(_hidden(position.state)) for position in original.positions)
    # Without hidden values, one change says as much as several.
    tries = _TRIES if hides else 1
    for _ in range(tries):
        change = Change(chooser.one(usable), chooser.below(1 << 16), chooser.below(1 << 16))
        pair = _Pair(rules, original, change)
        counted |= pair.run()
        # A leak may show only at the end, so go on until one pair gets there.
        if len(counted) == len(rules) and pair.whole:
            break
    if tally is not None:
        for rule in counted:
            tally[rule] += 1
    return int(bool(counted))
