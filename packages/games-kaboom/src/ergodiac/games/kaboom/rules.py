"""The course of a match: sections 2, 3 and 6 to 11 of the rules."""

from typing import cast

from ergodiac.games.kaboom.cards import EFFECTS, rank
from ergodiac.games.kaboom.effects import use_effect
from ergodiac.games.kaboom.match import Match, Part, Placed
from ergodiac.games.kaboom.pairs import make_pairs

__all__ = ["play"]


def play(match: Match) -> Part:
    """Play a match from the first look to the end."""
    turn = yield from match.ask(dict.fromkeys(range(match.players), "first_look"))
    for seat, action in sorted(turn.actions.items()):
        _ = match.look(seat, (seat, cast("int", action["pos"])), "first_look")
    yield from _deal_out(match)
    while match.ending is None:
        following = _next_turn(match)
        if isinstance(following, str):
            match.end(following)
            break
        match.cap_reached = _at_cap(match)
        match.active = following
        yield from _one_turn(match)
    hands = [list(hand) for hand in match.table.hands]
    match.journal.say("ended", why=match.ending, hands=hands)


def _at_cap(match: Match) -> bool:
    return sum(match.turns) >= match.config.turn_cap * match.players


def _next_turn(match: Match) -> int | str:
    """Return whose turn follows, or why play ends now."""
    dealer = match.config.dealer
    if match.cap_reached and match.active == dealer:
        return "turn_cap"
    for seat in match.after(match.active):
        if seat == match.caller:
            return "called"
        if seat not in match.out:
            return seat
        if _at_cap(match) and seat == dealer:
            return "turn_cap"
    return "last_player"


def _one_turn(match: Match) -> Part:
    me = match.active
    match.turns[me] += 1
    match.journal.say("turn", seat=me)
    card = match.draw()
    if card is None:
        return
    match.journal.say("drew", seat=me)
    since = match.journal.clock
    match.journal.tell(me, "drawn", card=card)
    match.drawn = (me, card)
    turn = yield from match.ask({me: "turn"}, {me: {"drawn": card}})
    match.drawn = None
    action = turn.actions.get(me)
    placed: list[Placed] = []
    if action is None:
        match.place(me, card, "pass")
        if me not in turn.busy:  # One slow answer costs one penalty (8.1).
            match.penalty(me, "pass")
    elif action["kind"] == "place":
        match.place(me, card, "play")
        placed.append((me, card))
    else:
        place = (me, cast("int", action["pos"]))
        old = match.table.take(place)
        match.table.put(place, card)
        _ = match.table.learn([me], place, "drawn", since)
        match.place(me, old, "swap", place)
        placed.append((me, old))
    yield from _settle(match, placed)
    yield from _deal_out(match)
    if match.ending is None and not isinstance(_next_turn(match), str):
        yield from _shuffle_step(match)
        yield from _call(match)


def _settle(match: Match, placed: list[Placed]) -> Part:
    """Make pairs for the card on the pile, and then use the effects.

    Args:
        match: The match.
        placed: The card that was placed, with who may use its effect, or nothing.
    """
    yield from make_pairs(match, placed)
    # Whoever went out so far waits for all the effects. Whoever goes out in one does not (9.3).
    waiting, match.waiting = match.waiting, []
    for seat, card in placed:
        effect = EFFECTS.get(rank(card))
        if match.ending is None and seat not in match.out and effect is not None:
            yield from use_effect(match, seat, effect)
            yield from _deal_out(match)
    match.waiting += waiting


def _deal_out(match: Match) -> Part:
    """Deal out the hands of the players who are out (9.2)."""
    if match.dealing_out or not match.waiting:
        return  # A hand that is being dealt out is finished first.
    match.dealing_out = True
    while match.waiting:
        first = min(match.waiting)
        match.waiting.remove(first)
        seat = first[1]
        while held := match.table.held(seat):
            place = (seat, held[0])
            match.no_cards = False
            match.place(seat, match.table.take(place), "dealt_out", place)
            yield from _settle(match, [])
    match.dealing_out = False
    if len(match.live()) <= 1 and not any(match.table.held(seat) for seat in match.out):
        match.end("last_player")


def _shuffle_step(match: Match) -> Part:
    asked = [seat for seat in match.live() if seat != match.caller]
    turn = yield from match.ask(dict.fromkeys(asked, "shuffle"))
    for seat, action in sorted(turn.actions.items()):
        if action["kind"] == "shuffle":
            match.journal.say("shuffled", seat=seat)
            match.table.shuffle(seat, match.journal.clock, match.config.hand_history)
    yield from _deal_out(match)


def _call(match: Match) -> Part:
    me, enough = match.active, match.config.turns_before_call
    allowed = (
        match.ending is None
        and match.caller is None
        and me not in match.out
        and not _at_cap(match)
        and all(match.turns[seat] >= enough for seat in match.live())
    )
    if not allowed:
        return
    turn = yield from match.ask({me: "call"})
    if turn.actions.get(me, {}).get("kind") == "call":
        match.caller = me
        match.journal.say("called", seat=me)
    yield from _deal_out(match)
