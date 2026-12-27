"""What one player of Kaboom can know, worked out from the events alone.

It is written from `specs/games/kaboom.md` and not from the code of the game. If the two agree, both
read the rules in the same way. The numbers in brackets are paragraphs of that page.
"""

import re
from collections import Counter, deque
from typing import Any

type Event = dict[str, Any]
type Spot = tuple[int, int]  # A seat and a position.

PRIVATE = {"seen", "drawn", "useless", "contest_lost"}
FIELDS = {  # Section 15.
    "looked": {"seat", "place", "why"},
    "seen": {"place", "card"},
    "turn": {"seat"},
    "recycled": {"cards"},
    "drew": {"seat"},
    "drawn": {"card"},
    "placed": {"seat", "card", "why", "place"},
    "tried": {"seat", "place", "card", "right"},
    "useless": {"empty", "repeat", "full"},
    "contest_lost": {"entries"},
    "given": {"seat", "pos", "place"},
    "penalty": {"seat", "pos", "why"},
    "swapped": {"seat", "pos", "place", "why"},
    "no_effect": {"seat", "why"},
    "shuffled": {"seat"},
    "called": {"seat"},
    "out": {"seat", "why"},
    "ended": {"why", "hands"},
}
WHY = {
    "looked": {"first_look", "six", "seven", "queen"},
    "placed": {"play", "swap", "pass", "pair", "dealt_out"},
    "penalty": {"wrong_try", "pass", "fault"},
    "swapped": {"jack", "queen"},
    "no_effect": {"six", "seven", "jack", "queen"},
    "out": {"hand_full", "faults", "forfeit"},
    "ended": {"empty_hand", "called", "turn_cap", "no_cards", "last_player"},
}
CARD = re.compile(r"([2-9]|10|[AJQK])[schd]|Jo")


def rank(card: str) -> str:
    return card if card == "Jo" else card[:-1]


def place(spot: Spot) -> dict[str, int]:
    return {"seat": spot[0], "pos": spot[1]}


class Follower:
    """One player's knowledge. Its public attributes have the names and forms of section 14."""

    def __init__(self, me: int, players: int, settings: dict[str, Any]) -> None:
        chosen = {name: value for name, value in settings.items() if value is not None}
        decks, dealt = chosen.get("decks", 1), chosen.get("dealt", 6)
        self.settings: dict[str, int] = {
            "decks": decks,
            "dealt": dealt,
            "hand_size": min(4 * dealt, 200),
            "dealer": 0,
            "turn_cap": 150 + 75 * (decks - 1),
            "turns_before_call": 5 * decks,
            "pair_rounds": 10,
            "hand_history": 10,
            "pile_history": 5,
            "log": 200 * decks,
        } | chosen
        self.me = me
        self.clock = 0
        self.dealer = self.settings["dealer"]
        self.active = self.dealer  # Until the first turn (1.7).
        self.caller: int | None = None
        self.turns = 0
        self.deck = 54 * decks - players * dealt
        self.held = [set(range(dealt)) for _ in range(players)]
        self.turns_of = [0] * players
        self.out = [False] * players
        self.pile: list[str] = []
        self.pile_history: deque[list[str]] = deque(maxlen=self.settings["pile_history"])
        self.drawn: str | None = None  # My own drawn card, until it is played.
        self.owed: list[list[Spot]] = [[] for _ in range(players)]  # In the order of the pairs.
        self.queen: list[Event] = []  # What I saw with the queen that is being used.
        self.tries = 0  # In the pair-making for this card.
        self.over = False
        self._heard: list[Event] = []
        self._memory: dict[Spot, dict[str, Any]] = {}
        self._hands: list[deque[Event]] = [
            deque(maxlen=self.settings["hand_history"]) for _ in range(players)
        ]
        self._drew_at: int | None = None  # When the active player drew, until the card is played.
        self._looks: dict[Spot, str] = {}  # My looks that no `seen` has answered yet.
        self._right: tuple[int, Spot, str] | None = None  # A right try, until its `placed`.
        self._giving = False
        self._event: Event = {}

    @property
    def known(self) -> list[Event]:
        return [place(spot) | seen for spot, seen in sorted(self._memory.items())]

    @property
    def hand_history(self) -> list[Event]:
        return sorted((entry for hand in self._hands for entry in hand), key=lambda e: e["at"])

    @property
    def log(self) -> list[Event]:
        """The last public events, and the private ones after each of them (10.3)."""
        return [event for event in self._heard if event["at"] > self.clock - self.settings["log"]]

    @property
    def priority(self) -> list[int]:
        """All who are still in, from the seat after the active player (1.8)."""
        ring = [(self.active + 1 + step) % len(self.out) for step in range(len(self.out))]
        return [seat for seat in ring if not self.out[seat]]

    def unanswered(self) -> str | None:
        """Return what this player should have been told by now, or None."""
        if self._looks:
            return f"no `seen` for {self._looks}"
        if self._drew_at is not None and self.active == self.me and self.drawn is None:
            return "no `drawn` for the card that this player drew"
        return "no `placed` for a right try" if self._right else None

    def hear(self, event: Event) -> None:
        """Take in the next event that this player is sent."""
        self._event = event
        kind, why = event.get("kind", ""), event.get("why")
        self._check(kind in FIELDS, "there is no such kind of event")
        self._check(set(event) == FIELDS[kind] | {"at", "kind"}, f"it should have {FIELDS[kind]}")
        self._check(kind not in WHY or why in WHY[kind], "there is no such reason")
        self._check("card" not in event or CARD.fullmatch(event["card"]), "that is no card")
        self._check("seat" not in event or 0 <= event["seat"] < len(self.held), "no such seat")
        self._check(not self.over, "it comes after the end")
        now = self.clock if kind in PRIVATE else self.clock + 1
        self._check(event["at"] == now, f"its time should be {now}")
        self.clock = now
        if kind not in PRIVATE:
            self._step(kind, why)
        getattr(self, f"_{kind}")(event)
        self._heard.append(event)
        self._count()

    def _check(self, good: object, problem: str) -> None:
        if not good:
            message = f"player {self.me} heard {self._event}: {problem}"
            raise AssertionError(message)

    def _step(self, kind: str, why: str | None) -> None:
        """End what does not last beyond the next public event."""
        pair = (kind, why) == ("placed", "pair")
        self._check(pair or not self._right, "a right try should be followed by its `placed`")
        # Debts last from the tries of a round until the cards are given (4.8). What was owed and
        # not given is then forgotten. Somebody may go out while the cards are given.
        in_round = not self._giving and (pair or kind == "tried")
        if kind not in ("given", "out") and not in_round:
            self.owed = [[] for _ in self.owed]
        self._giving = kind == "given" or (self._giving and kind == "out")
        if (kind, why) != ("looked", "queen"):
            self.queen = []

    def _count(self) -> None:
        """No card can be in more places than there are copies of it."""
        cards = [*self.pile, *(seen["card"] for seen in self._memory.values())]
        for card, count in Counter(cards + ([self.drawn] if self.drawn else [])).items():
            most = self.settings["decks"] * (2 if card == "Jo" else 1)
            self._check(count <= most, f"{card} is now in {count} places")

    def _spot(self, seat: int, pos: int, *, holds: bool | None = True) -> Spot:
        self._check(0 <= seat < len(self.held), f"there is no seat {seat}")
        self._check(0 <= pos < self.settings["hand_size"], f"there is no position {pos}")
        state = "holds a card" if pos in self.held[seat] else "is empty"
        fits = holds is None or (pos in self.held[seat]) == holds
        self._check(fits, f"position {pos} of player {seat} {state}")
        return seat, pos

    def _in(self, seat: int) -> None:
        self._check(not self.out[seat], f"player {seat} is out")

    def _agree(self, spot: Spot, card: str) -> None:
        seen = self._memory.get(spot, {"card": card})
        self._check(seen["card"] == card, f"this player knows the card at {spot} as {seen}")

    def _looked(self, event: Event) -> None:
        seat, why, spot = event["seat"], event["why"], self._spot(**event["place"])
        self._in(seat)
        self._in(spot[0])
        own = spot[0] == seat
        self._check(why == "queen" or own == (why != "seven"), "it is in the wrong hand")
        self._check(why != "first_look" or not self.turns, "the first look is over")
        if seat == self.me:
            sides = [seen["seat"] == seat for seen in self.queen]
            self._check(own not in sides, "a queen looks once at each side")
            self._looks[spot] = why

    def _seen(self, event: Event) -> None:
        spot = self._spot(**event["place"])
        self._check(spot in self._looks, "this player did not look there")
        self._agree(spot, event["card"])
        self._memory[spot] = {"card": event["card"], "since": event["at"], "how": "looked"}
        if self._looks.pop(spot) == "queen":
            self.queen.append(place(spot) | {"card": event["card"]})

    def _turn(self, event: Event) -> None:
        self._check(self._drew_at is None, "the last drawn card was not played")
        self._check(self.priority[:1] == [event["seat"]], "not their turn")
        self._check(event["seat"] != self.caller, "the round after the call is over")
        self.active = event["seat"]
        self.turns += 1
        self.turns_of[event["seat"]] += 1

    def _recycled(self, event: Event) -> None:
        self._check(self.deck == 0, f"the deck still has {self.deck} cards")
        self._check(event["cards"] == len(self.pile) - 1 > 0, f"the pile has {len(self.pile)}")
        self.pile_history.append(sorted(self.pile))
        self.deck = event["cards"]
        self.pile = self.pile[-1:]

    def _take(self) -> None:
        self._check(self.deck > 0, "the deck is empty")
        self.deck -= 1

    def _drew(self, event: Event) -> None:
        self._check(event["seat"] == self.active, f"it is the turn of {self.active}")
        self._check(self._drew_at is None, "there is a drawn card already")
        self._take()
        self._drew_at = event["at"]

    def _drawn(self, event: Event) -> None:
        mine = self.active == self.me and self._drew_at is not None and self.drawn is None
        self._check(mine, "this player drew no card")
        self.drawn = event["card"]

    def _placed(self, event: Event) -> None:
        seat, card, why = event["seat"], event["card"], event["why"]
        self.pile.append(card)
        self._check((event["place"] is None) == (why in ("play", "pass")), "wrong `place`")
        spot = None if event["place"] is None else self._spot(**event["place"])
        if spot is not None:
            self._agree(spot, card)
            self._memory.pop(spot, None)
        if why == "pair":
            self._check(self._right == (seat, spot, card), "there was no such right try")
            self._right = None
        else:
            self.tries = 0
            self._check(spot is None or spot[0] == seat, "it is from another hand")
        if why in ("play", "pass", "swap"):
            self._play(seat, card, spot)
        elif spot is not None:
            lowest = spot[1] == min(self.held[spot[0]])
            self._check(why == "pair" or (self.out[seat] and lowest), "not the next to deal out")
            self.held[spot[0]].remove(spot[1])

    def _play(self, seat: int, card: str, spot: Spot | None) -> None:
        self._check(seat == self.active and self._drew_at is not None, "this player has no card")
        if seat == self.me:
            self._check(self.drawn is not None, "this player was not told the drawn card")
            self._check(spot or card == self.drawn, f"the drawn card is {self.drawn}")
            if spot:
                self._memory[spot] = {"card": self.drawn, "since": self._drew_at, "how": "drawn"}
        self.drawn = self._drew_at = None

    def _tried(self, event: Event) -> None:
        seat, card, spot = event["seat"], event["card"], self._spot(**event["place"])
        self._in(seat)
        self._check(self.pile and self._drew_at is None, "there is nothing to pair with")
        # Cards that were paired in this round have already left `held`, so this is rule 4.6.
        self._check(len(self.held[seat]) > len(self.owed[seat]), "the player has no free card")
        self._agree(spot, card)
        right = rank(card) == rank(self.pile[-1])
        self._check(event["right"] is right, f"the target is {self.pile[-1]}")
        self.tries += 1
        if not right:
            self._memory[spot] = {"card": card, "since": event["at"], "how": "tried"}
            return
        self._right = seat, spot, card
        if spot[0] != seat:
            self.owed[seat].append(spot)

    def _useless(self, event: Event) -> None:
        counts = [event[why] for why in ("empty", "repeat", "full")]
        self._check(min(counts) >= 0 < sum(counts), "it should count at least one entry")

    def _contest_lost(self, event: Event) -> None:
        lost = [self._spot(**entry, holds=None) for entry in event["entries"]]
        self._check(lost and len(set(lost)) == len(lost), "it should name each lost entry once")

    def _given(self, event: Event) -> None:
        seat, source = event["seat"], self._spot(event["seat"], event["pos"])
        target = self._spot(**event["place"], holds=False)
        self._check(self.owed[seat][:1] == [target], f"the player owes {self.owed[seat]}")
        self.owed[seat].pop(0)
        self.held[seat].remove(source[1])
        self.held[target[0]].add(target[1])
        if source in self._memory:
            self._memory[target] = self._memory.pop(source)

    def _penalty(self, event: Event) -> None:
        seat, pos = self._spot(event["seat"], event["pos"], holds=False)
        self._in(seat)
        self._check(set(range(pos)) <= self.held[seat], "it is not the first empty position")
        self._take()
        self.held[seat].add(pos)

    def _swapped(self, event: Event) -> None:
        one, two = self._spot(event["seat"], event["pos"]), self._spot(**event["place"])
        self._check(one[0] != two[0], "both cards are in the same hand")
        self._in(one[0])
        self._in(two[0])
        first, second = self._memory.pop(one, None), self._memory.pop(two, None)
        self._memory |= {two: first} if first else {}
        self._memory |= {one: second} if second else {}

    def _no_effect(self, _: Event) -> None:
        """It teaches nothing. The player may have gone out by the same fault."""

    def _shuffled(self, event: Event) -> None:
        seat = event["seat"]
        self._in(seat)
        self._check(seat != self.caller, "the caller does not shuffle")
        cards = [self._memory.pop(spot)["card"] for spot in list(self._memory) if spot[0] == seat]
        entry = {"seat": seat, "cards": sorted(cards), "size": len(self.held[seat])}
        self._hands[seat].append(entry | {"at": event["at"]})

    def _called(self, event: Event) -> None:
        self._check(event["seat"] == self.active and self.caller is None, "this player cannot call")
        self._in(event["seat"])
        had = min(turns for turns, out in zip(self.turns_of, self.out, strict=True) if not out)
        self._check(had >= self.settings["turns_before_call"], "it is too early to call")
        cap = self.settings["turn_cap"] * len(self.out)
        self._check(self.turns < cap, "the turn cap is reached")
        self.caller = event["seat"]

    def _out(self, event: Event) -> None:
        seat = event["seat"]
        self._in(seat)
        full = len(self.held[seat]) == self.settings["hand_size"]
        self._check(event["why"] != "hand_full" or full, "the hand has an empty position")
        self.out[seat] = True

    def _ended(self, _: Event) -> None:
        self.over = True


def _same(field: str, got: object, want: object) -> None:
    assert got == want, f"{field}: the observation has {got!r}, and the events say {want!r}"


def compare(follower: Follower, observation: dict[str, Any]) -> None:
    """Check every field of an observation that the events determine.

    `faults` is left out, because no event tells of every fault. The round in `now` can only be
    narrowed down.
    """
    assert (missing := follower.unanswered()) is None, missing
    want: dict[str, Any] = {
        "me": follower.me,
        "clock": follower.clock,
        "active": follower.active,
        "dealer": follower.dealer,
        "caller": follower.caller,
        "turns": follower.turns,
        "deck": follower.deck,
        "players": [
            {"held": sorted(held), "turns": turns, "out": out}
            for held, turns, out in zip(follower.held, follower.turns_of, follower.out, strict=True)
        ],
        "pile": follower.pile,
        "known": follower.known,
        "hand_history": follower.hand_history,
        "pile_history": list(follower.pile_history),
        "log": follower.log,
    }
    _same("the names of the fields", set(observation), {*want, "faults", "now"})
    # The page leaves these two orders open.
    known = sorted(observation["known"], key=lambda entry: (entry["seat"], entry["pos"]))
    players = [player | {"held": sorted(player["held"])} for player in observation["players"]]
    for field, value in (observation | {"known": known, "players": players}).items():
        if field in want:
            _same(field, value, want[field])
    _compare_now(follower, observation["now"])


def _compare_now(follower: Follower, now: dict[str, Any]) -> None:
    want = {
        "drawn": follower.drawn,
        "looked": follower.queen,
        "owed": [place(spot) for spot in follower.owed[follower.me]],
        "priority": follower.priority,
    }
    _same("now: whether it has `drawn`", "drawn" in now, follower.drawn is not None)
    _same("now: whether it has `looked`", "looked" in now, bool(follower.queen))
    _same("now: `round` with `priority`", "round" in now, "priority" in now)
    for field, value in now.items():
        if field != "round":
            assert field in want, f"now.{field}: the page has no such field"
            _same(f"now.{field}", value, want[field])
            continue
        # Another round follows only after one with a try (4.2).
        most = min(follower.tries + 1, follower.settings["pair_rounds"])
        least = min(2, most)
        assert least <= value <= most, f"now.round: {value} is not from {least} to {most}"
