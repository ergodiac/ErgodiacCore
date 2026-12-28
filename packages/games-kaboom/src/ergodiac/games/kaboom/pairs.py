"""Pair-making: section 4 of the rules."""

from collections.abc import Generator, Mapping
from typing import NamedTuple, cast

from ergodiac.core.env import Turn
from ergodiac.games.kaboom.cards import rank
from ergodiac.games.kaboom.match import Match, Part, Placed, ref
from ergodiac.games.kaboom.table import Place

__all__ = ["make_pairs"]


class _Bid(NamedTuple):
    """A wish to try a card. Of several for one card, the smallest wins (4.4)."""

    number: int
    knows: bool
    unlearnt: int  # The later the player learnt the card, the smaller.
    priority: int
    seat: int


def make_pairs(match: Match, placed: list[Placed]) -> Part:
    """Play the rounds of pair-making for the card on the pile.

    Args:
        match: The match.
        placed: The cards whose effects come afterwards. Each pair adds one.
    """
    for number in range(1, match.config.pair_rounds + 1):
        live = match.live()
        if match.no_cards or not live:
            return
        about = {
            "round": number,
            "priority": [seat for seat in match.after(match.active) if seat in live],
        }
        turn = yield from match.ask(dict.fromkeys(live, "pair"), dict.fromkeys(live, about))
        tried = yield from _round(match, turn, placed)
        if any(not match.table.held(seat) for seat in match.live()):
            match.end("empty_hand")
        if not tried:
            return


def _round(match: Match, turn: Turn, placed: list[Placed]) -> Generator[dict[int, str], Turn, int]:
    """Play one round, and return how many cards were tried."""
    tries = _contests(match, turn)
    paired: list[Place] = []
    owed: dict[int, list[Place]] = {}
    penalties: list[tuple[int, str]] = []
    tried = 0
    for bid, place in tries:
        seat = bid.seat
        gone = sum(owner == seat for owner, _ in paired)
        if len(match.table.held(seat)) - gone - len(owed.get(seat, [])) <= 0:
            continue
        tried += 1
        card = match.table.card(place)
        right = rank(card) == rank(match.table.pile[-1])
        match.journal.say("tried", seat=seat, place=ref(place), card=card, right=right)
        if right:
            match.place(seat, card, "pair", place)
            paired.append(place)
            placed.append((seat, card))
            if place[0] != seat:
                owed.setdefault(seat, []).append(place)
        else:
            everybody = range(match.players)
            _ = match.table.learn(everybody, place, "tried", match.journal.clock)
            penalties.append((seat, "wrong_try"))
    for place in paired:
        _ = match.table.take(place)
    yield from _give(match, owed)
    # One slow answer is one fault, however many rounds the bot misses with it (8.1).
    for seat in sorted(turn.faults.keys() - turn.busy):
        match.pair_faults[seat] += 1
        if match.pair_faults[seat] % match.config.faults_per_card == 0:
            penalties.append((seat, "fault"))
    for seat, why in penalties:
        match.penalty(seat, why)
    return tried


def _useful(match: Match, seat: int, queue: list[Mapping[str, int]]) -> list[Place]:
    """Take the useless entries out of a queue. The others move up (4.3)."""
    good: list[Place] = []
    named: set[Place] = set()
    # Only counts, because a bot can send very long queues, and it knows itself what it sent.
    useless = {"empty": 0, "repeat": 0, "full": 0}
    for entry in queue:
        place = (entry["seat"], entry["pos"])
        if match.table.at(place) is None:
            useless["empty"] += 1
        elif place in named:
            useless["repeat"] += 1
        elif len(good) >= match.config.queue:
            useless["full"] += 1
        else:
            good.append(place)
        named.add(place)
    if any(useless.values()):
        match.journal.tell(seat, "useless", **useless)
    return good


def _contests(match: Match, turn: Turn) -> list[tuple[_Bid, Place]]:
    """Decide who tries which card, and return the tries in their order."""
    order = match.after(match.active)
    bids: dict[Place, list[_Bid]] = {}
    for seat, action in sorted(turn.actions.items()):
        queue = cast("list[Mapping[str, int]]", action["queue"])
        for number, place in enumerate(_useful(match, seat, queue)):
            known = match.table.known[seat].get(place)
            since = 0 if known is None else known.since
            bid = _Bid(number, known is not None, -since, order.index(seat), seat)
            bids.setdefault(place, []).append(bid)
    tries: list[tuple[_Bid, Place]] = []
    lost: list[tuple[_Bid, Place]] = []
    for place, wishes in bids.items():
        first, *others = sorted(wishes)
        tries.append((first, place))
        lost += [(bid, place) for bid in others]
    # In the order of the player's own queue: any other could tell something about the others.
    for seat in sorted({bid.seat for bid, _ in lost}):
        entries = [ref(place) for bid, place in sorted(lost) if bid.seat == seat]
        match.journal.tell(seat, "contest_lost", entries=entries)
    return sorted(tries, key=lambda one: (one[0].number, one[0].priority))


def _give(match: Match, owed: Mapping[int, list[Place]]) -> Part:
    """Let everybody choose the cards that they owe, and move them (4.8)."""
    own = {seat: match.table.held(seat) for seat in owed if match.table.held(seat)}
    if not own:
        return
    about = {seat: {"owed": [ref(place) for place in owed[seat]]} for seat in own}
    turn = yield from match.ask(dict.fromkeys(own, "give"), about, same_round=True)
    for seat, held in own.items():
        count = min(len(held), len(owed[seat]))
        if seat in turn.actions:
            chosen = cast("list[int]", turn.actions[seat]["positions"])
        else:
            chosen = match.rng.stream("give").sample(held, count)
        for pos, place in zip(chosen, owed[seat], strict=False):
            match.table.exchange((seat, pos), place)
            match.journal.say("given", seat=seat, pos=pos, place=ref(place))
