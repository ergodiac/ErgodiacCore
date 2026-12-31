"""A plain text view of a replay, for a terminal. It works for every game.

The text in a replay comes from bots, games and strangers. A terminal obeys some characters, such as
those that move the cursor, so every line goes through `clean`.
"""

import json
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import replace
from itertools import chain
from typing import Final, final

from pydantic import JsonValue

from ergodiac.core.models import Seat
from ergodiac.core.replay import (
    ActionRecord,
    Audience,
    EventRecord,
    Fault,
    Header,
    Replay,
    ReplayError,
    Result,
    Step,
    publish,
)

__all__ = ["clean", "text_view"]

_LONG: Final = 300
"""How many characters of one value are shown."""

_WIDE: Final = 90
"""Fields go on one line if they fit in this many characters."""

_INVISIBLE: Final = frozenset("\u034f\u115f\u1160\u17b4\u17b5\u2800\u3164\uffa0")
_VARIATION_RANGES: Final = (
    (0xFE00, 0xFE0F),
    (0x180B, 0x180D),
    (0x180F, 0x180F),
    (0xE0100, 0xE01EF),
)


def _variation(code: int) -> bool:
    return any(start <= code <= end for start, end in _VARIATION_RANGES)


def _visible(char: str) -> bool:
    return (
        char.isprintable()
        and not char.isspace()
        and char not in _INVISIBLE
        and not _variation(ord(char))
    )


def clean(text: str) -> str:
    r"""Make text from a stranger safe to print on a terminal.

    Args:
        text: Any text.

    Returns:
        One line, in which every character that cannot be seen is written as an escape such as
        `\u001b`. This covers control characters, line breaks and changes of the writing direction.
        A variation selector stays if it follows a character that can be seen, as in many emoji.
    """
    if text.isascii() and text.isprintable():
        return text
    return "".join(
        char
        if char.isprintable()
        and char not in _INVISIBLE
        and (not _variation(ord(char)) or (index > 0 and _visible(text[index - 1])))
        else f"\\u{ord(char):04x}"
        if ord(char) <= 0xFFFF  # noqa: PLR2004  # reason: the largest code with four digits
        else f"\\U{ord(char):08x}"
        for index, char in enumerate(text)
    )


def _players(seats: Sequence[Seat]) -> str:
    if not seats:
        return "nobody"
    if len(seats) == 1:
        return f"player {seats[0]}"
    return f"players {', '.join(map(str, seats[:-1]))} and {seats[-1]}"


def _word(text: str) -> str:
    """Show a name as it is if it is a plain word, and in quotes if not."""
    return text if text.isascii() and text.isidentifier() else json.dumps(text, ensure_ascii=False)


def _value(value: JsonValue) -> str:
    """Write a value as JSON, but with hidden values in a form that is easier to read."""
    if isinstance(value, list):
        return f"[{', '.join(map(_value, value))}]"
    if not isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    if "$redacted" in value:
        return "<hidden>"
    marker = value.get("$hidden")
    listed = marker.get("visible_to") if isinstance(marker, dict) else None
    # The reader does not check the marks in `debug`. A broken one is shown as it is.
    if isinstance(marker, dict) and isinstance(listed, list) and "value" in marker:
        seats = [seat for seat in listed if isinstance(seat, int)]
        return f"<{_value(marker['value'])} known to {_players(seats)}>"
    fields = (
        f"{json.dumps(name, ensure_ascii=False)}: {_value(item)}" for name, item in value.items()
    )
    return f"{{{', '.join(fields)}}}"


def _fields(value: JsonValue) -> dict[str, str]:
    """Write each field of an object. Anything else becomes one field without a name."""
    if isinstance(value, dict) and not any(name.startswith("$") for name in value):
        return {f"{_word(name)}=": _value(item) for name, item in value.items()}
    return {"": _value(value)}


def _score(score: float) -> str:
    return str(int(score)) if score.is_integer() and abs(score) < 2**53 else str(score)


@final
class _View:
    """Writes the records of one replay as lines."""

    def __init__(self, header: Header, *, full: bool) -> None:
        self._header = header
        self._full = full
        self._state: dict[str, str] = {}
        self._masked = header.audience.kind != "organiser" and not header.revealed

    def _short(self, text: str) -> str:
        if self._full or len(text) <= _LONG:
            return text
        return f"{text[:_LONG]}... ({len(text)} characters)"

    def _player(self, seat: Seat) -> str:
        return f"player {seat} ({self._short(self._header.players[seat].name)})"

    def _listed(self, label: str, fields: Mapping[str, str]) -> Iterator[str]:
        """Write fields on one line, or on a line for each if that would be too long."""
        parts = [f"{self._short(name)}{self._short(text)}" for name, text in fields.items()]
        line = ", ".join(parts)
        for part in [line] if len(line) <= _WIDE else parts:
            yield f"  {label}: {part or 'nothing'}"

    def _said(self, kind: str, value: JsonValue) -> str:
        """Write an action or an event: its kind, and then its fields."""
        fields = {} if value is None else _fields(value)
        return " ".join([kind, *(self._short(name + text) for name, text in fields.items())])

    def _move(self, action: Mapping[str, JsonValue]) -> str:
        kind = action.get("kind")
        if not isinstance(kind, str):
            return self._short(_value(dict(action)))
        rest = {name: item for name, item in action.items() if name != "kind"}
        return self._said(self._short(_word(kind)), rest)

    def heading(self) -> Iterator[str]:
        header = self._header
        game = header.game
        yield f"{self._short(game.name)}, rules version {game.rules_version}"
        yield f"  match: {self._short(header.match_id)}, started {header.created_at}"
        for seat in range(len(header.players)):
            yield f"  {self._player(seat)}"
        yield from self._listed("settings", _fields(header.config))
        clock = header.clock
        yield f"  time: {clock.per_move_ms} ms for each move, and {clock.bank_ms} ms in the bank"
        viewer = header.audience
        if not self._masked:
            shown = "everything, also what was hidden from players"
        elif viewer.seat is not None:
            shown = f"only what player {viewer.seat} could see"
        else:
            shown = f"only what a {self._short(viewer.kind)} could see"
        yield f"  shown: {shown}"
        if not self._full:
            yield "  Each step shows the parts of the state that changed."

    def _action(self, record: ActionRecord) -> str:
        if record.action is not None:
            move = self._move(record.action)
        elif self._masked and record.seat != self._header.audience.seat:
            move = "a move that this copy does not show"
        else:
            move = ""
        text = move or "no move"
        if record.status == "forfeit":
            text = "forfeits"
        elif record.status != "ok":
            text = self._short(_word(record.status))
        about = [] if record.code in {None, record.status} else [_word(record.code or "")]
        about += [record.reason] if record.reason else []
        about += ["still busy with an earlier request"] if record.busy else []
        if about:
            text += f" ({self._short(': '.join(about))})"
        if move and record.status not in {"ok", "forfeit"}:
            text += f". The move that counted: {move}"
        if record.wall_ns is not None:
            text += f" [{record.wall_ns / 1e6:.1f} ms]"
        return f"  {self._player(record.seat)}: {text}"

    def _event(self, event: EventRecord) -> str:
        text = self._said(self._short(_word(event.kind)), event.payload)
        if event.visible_to is None:
            return f"  event: {text}"
        # A player's copy does not say who else saw the event.
        seen = "private" if self._masked else f"seen by {_players(event.visible_to)}"
        return f"  event: {text} ({seen})"

    def _changes(self, state: JsonValue) -> Iterator[str]:
        fields = _fields(state)
        before, self._state = self._state, fields
        if self._full or not before:
            yield from self._listed("state", fields)
            return
        changed = {name: text for name, text in fields.items() if before.get(name) != text}
        gone = {
            name.removesuffix("="): " is gone" for name in before if name and name not in fields
        }
        if changed or gone:
            yield from self._listed("state", changed | gone)

    def step(self, step: Step) -> Iterator[str]:
        yield ""
        yield f"step {step.step}{': the start' if step.step == 0 else ''}"
        yield from map(self._action, step.actions)
        yield from map(self._event, step.events)
        yield from self._changes(step.state)
        if self._full:
            for draw in step.draws:
                call = f"{_word(draw.op)}({', '.join(map(str, draw.args))})"
                yield f"  random: {_word(draw.stream)} {call} = {draw.value}"
        if step.debug is not None:
            yield from self._listed("debug", _fields(step.debug))
        if step.requests:
            asked = (f"player {ask.seat} ({_word(ask.phase)})" for ask in step.requests)
            yield f"  next: {self._short(', '.join(asked))}"
        if step.over:
            yield "  The game is over."

    def _fault(self, fault: Fault) -> str:
        cause = "no player" if fault.seat is None else self._player(fault.seat)
        when = "" if fault.step is None else f", asked in step {fault.step}"
        return f"  fault: {self._short(_word(fault.code))}, caused by {cause}{when}"

    def result(self, result: Result) -> Iterator[str]:
        yield ""
        outcome = result.outcome
        yield f"result: {self._short(_word(result.status))}"
        if outcome is None:
            yield "  The match has no scores."
        else:
            yield f"  reason: {outcome.reason}"
            for seat, score in enumerate(outcome.scores):
                rank = "" if outcome.ranks is None else f", rank {outcome.ranks[seat]}"
                forfeit = ", forfeited" if seat in outcome.forfeits else ""
                yield f"  {self._player(seat)}: score {_score(score)}{rank}{forfeit}"
            if outcome.detail:
                yield from self._listed("detail", _fields(outcome.detail))
        if result.stopped is not None:
            yield f"  stopped early: {self._short(_word(result.stopped))}"
        yield from map(self._fault, result.faults)
        if result.last_actions:
            yield "  The game failed after it was sent this:"
            yield from (f"  {self._action(action)}" for action in result.last_actions)
        yield from (f"  note: {self._short(note)}" for note in result.notes)


def _for_player(replay: Replay, header: Header, player: Seat) -> Replay:
    """Leave out what a player could not see."""
    count = len(header.players)
    if not 0 <= player < count:
        message = f"there is no player {player}. The match has {_players(range(count))}"
        raise ReplayError(message)
    viewer = header.audience
    if viewer.seat == player and not header.revealed:
        return replay
    if viewer.kind != "organiser":
        message = f"this is a published copy, so it cannot show what player {player} could see"
        raise ReplayError(message)
    # A damaged replay may not be published, but the records before the damage are sound.
    verdict = "incomplete" if replay.verdict == "damaged" else replay.verdict
    shown = publish(
        replace(replay, verdict=verdict),
        Audience(kind="player", seat=player),
        reveal=False,
        seeds=False,
    )
    return replace(shown, verdict=replay.verdict, problem=replay.problem)


def _lines(replay: Replay, header: Header, *, full: bool) -> Iterator[str]:
    view = _View(header, full=full)
    warning: Iterable[str] = ()
    if replay.verdict == "damaged":
        warning = ("", f"Warning: the file is damaged, so this may be wrong ({replay.problem}).")
    yield from view.heading()
    yield from warning
    yield from chain.from_iterable(map(view.step, replay.steps))
    if replay.result is not None:
        yield from view.result(replay.result)
    yield from warning
    if replay.verdict == "incomplete":
        yield ""
        yield "The file ends here. The match is still running, or the file was cut off."


def text_view(replay: Replay, *, player: Seat | None = None, full: bool = False) -> Iterator[str]:
    """Show a replay step by step.

    Each step says who acted, what they did and what went wrong, what happened, what changed in the
    state, and who is next. The end gives the scores and the reason.

    Args:
        replay: The replay, from `ergodiac.core.replay_file.read_replay`. If it is incomplete or
            damaged, the text says so.
        player: Show only what this player could see. The usual value shows all that is in the file.
        full: Show the whole state in every step and the random draws, and never shorten a value.

    Returns:
        The lines, without line endings. They are safe to print on a terminal.

    Raises:
        ReplayError: If the replay has no header, the player is not in the match, or this copy was
            made for somebody else.
    """
    header = replay.header
    if header is None:
        message = f"this is not a replay, or it has no header. {replay.problem or ''}".rstrip()
        raise ReplayError(message)
    if player is not None:
        replay = _for_player(replay, header, player)
        header = replay.header or header  # The copy's header says who it is for.
    return map(clean, _lines(replay, header, full=full))
