"""The effects of sixes, sevens, jacks and queens: section 5 of the rules."""

from collections.abc import Generator, Mapping
from typing import cast

from ergodiac.core.env import Turn
from ergodiac.games.kaboom.match import Match, Part, ref
from ergodiac.games.kaboom.table import Place

__all__ = ["targets", "use_effect"]

type _Used = Generator[dict[int, str], Turn, bool]


def targets(match: Match, seat: int) -> tuple[list[Place], list[Place]]:
    """Return the places that an effect can reach: the player's own, and those of the others."""
    own = [(seat, pos) for pos in match.table.held(seat)]
    others = [(o, pos) for o in match.live() if o != seat for pos in match.table.held(o)]
    return own, others


def use_effect(match: Match, seat: int, effect: str) -> Part:
    """Let a player use the effect of a card that they placed.

    Args:
        match: The match.
        seat: The player.
        effect: `six`, `seven`, `jack` or `queen`.
    """
    own, others = targets(match, seat)
    possible = {"six": bool(own), "seven": bool(others)}.get(effect, bool(own and others))
    use = {"jack": _jack, "queen": _queen}.get(effect, _look)
    used = possible and (yield from use(match, seat, effect))
    if not used and seat not in match.out:
        match.journal.say("no_effect", seat=seat, why=effect)


def _place(turn: Turn, seat: int) -> Place | None:
    """Return the place that a player named, or None if there was no answer or it was `skip`."""
    action = turn.actions.get(seat)
    if action is None or action["kind"] == "skip":
        return None
    at = cast("Mapping[str, int]", action["at"])
    return at["seat"], at["pos"]


def _swap(match: Match, seat: int, pos: int, place: Place, why: str) -> None:
    match.table.exchange((seat, pos), place)
    match.journal.say("swapped", seat=seat, pos=pos, place=ref(place), why=why)


def _look(match: Match, seat: int, effect: str) -> _Used:
    place = _place((yield from match.ask({seat: effect})), seat)
    if place is not None:
        _ = match.look(seat, place, effect)
    return place is not None


def _jack(match: Match, seat: int, effect: str) -> _Used:
    turn = yield from match.ask({seat: effect})
    place = _place(turn, seat)
    if place is not None:
        _swap(match, seat, cast("int", turn.actions[seat]["pos"]), place, effect)
    return place is not None


def _queen(match: Match, seat: int, effect: str) -> _Used:
    """Look at two cards in up to two requests, and decide in a third."""
    seen: list[Place] = []
    looked: list[dict[str, object]] = []
    for phase in ("queen", "queen_second"):
        now = {seat: {"looked": looked}} if looked else None
        place = _place((yield from match.ask({seat: phase}, now)), seat)
        if place is None:
            return False
        seen.append(place)
        looked.append({**ref(place), "card": match.look(seat, place, effect)})
    turn = yield from match.ask({seat: "queen_swap"}, {seat: {"looked": looked}})
    if turn.actions.get(seat, {}).get("kind") != "swap":
        return False
    # Seat by seat: the player's own place comes first.
    mine, theirs = sorted(seen, key=lambda place: place[0] != seat)
    _swap(match, seat, mine[1], theirs, effect)
    return True
