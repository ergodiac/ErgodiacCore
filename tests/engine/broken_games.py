"""Games with one mistake each, to examine the game checker.

`CORRECT` holds three small games that keep every rule in `specs/games/README.md`. `BROKEN` holds
variants of them, listed by the code of the check that must catch them. `ALSO` names other codes
that may honestly be reported for the same mistake.

Every class is at module level, so that a new Python process can import it.
"""

import random
import time
from collections.abc import Mapping
from typing import ClassVar, override

from pydantic import Field

from ergodiac.core.env import (
    Action,
    Environment,
    InputModel,
    LegalAction,
    Outcome,
    Properties,
    Turn,
    allow,
    allow_any,
    hidden,
    integer,
    number,
    one_of,
    some_of,
)
from ergodiac.core.env.game import GameClass

# The correct games.


class LanternsConfig(InputModel):
    """The settings of `Lanterns`."""

    rounds: int = Field(default=8, ge=1, le=20, description="Turns for each player.")


class Lanterns(Environment[LanternsConfig]):
    """Two players take turns with three hidden lanterns each, numbered 1 to 14.

    A turn is one of: light a lantern, which scores its number; burn one and draw another; peek at
    one of the rival's; or trade the lanterns in the same place. With no lantern left, a player
    passes.
    """

    properties: ClassVar[Properties] = Properties(
        name="lanterns", rules_version=1, min_players=2, max_players=2, max_steps=60
    )

    @override
    def setup(self) -> None:
        self.deck = list(range(1, 15))
        self.rng.stream("deck").shuffle(self.deck)
        self.hands: list[list[int | None]] = [[self.deck.pop() for _ in range(3)] for _ in (0, 1)]
        # Who has seen the lantern in each place.
        self.known = [[{seat} for _ in range(3)] for seat in (0, 1)]
        self.lit: list[list[int]] = [[], []]
        self.burned: list[int] = []
        self.turns = 0
        self.out: set[int] = set()
        self.news: list[dict[str, object]] = []
        self.turn = self.rng.stream("first").randint(0, 1)
        self.announce("started", {"player": self.turn})
        self.tell_hands()

    def announce(self, kind: str, payload: dict[str, object]) -> None:
        """Tell everybody, and show it in the state until the next step."""
        self.news.append({"kind": kind, **payload})
        self.emit(kind, payload)

    def tell_hands(self) -> None:
        for seat in (0, 1):
            self.emit("dealt", {"hand": self.hands[seat]}, visible_to=[seat])

    def filled(self, seat: int) -> list[int]:
        return [place for place in range(3) if self.hands[seat][place] is not None]

    @override
    def to_act(self) -> dict[int, str]:
        return {self.turn: "turn"}

    @override
    def observe(self, seat: int) -> dict[str, object]:
        return {
            "hand": list(self.hands[seat]),
            "rival_places": self.filled(1 - seat),
            "lit": self.lit,
            "burned": self.burned,
            "deck": len(self.deck),
            "turns": self.turns,
        }

    def peekable(self, seat: int) -> list[int]:
        rival = 1 - seat
        return [place for place in self.filled(rival) if seat not in self.known[rival][place]]

    @override
    def legal(self, seat: int) -> list[LegalAction]:
        mine = self.filled(seat)
        if not mine:
            return [allow("pass")]
        rules = [allow("light", place=one_of(mine))]
        if self.deck:
            rules.append(allow("burn", place=one_of(mine)))
        if places := self.peekable(seat):
            rules.append(allow("peek", place=one_of(places)))
        if places := [place for place in mine if place in self.filled(1 - seat)]:
            rules.append(allow("trade", place=one_of(places)))
        return rules

    @override
    def apply(self, turn: Turn) -> None:
        self.news = []
        if turn.forfeits:
            self.out |= turn.forfeits
            self.announce("left", {"player": self.turn})
            return
        action = turn.actions[self.turn]
        {
            "pass": self.do_pass,
            "light": self.do_light,
            "burn": self.do_burn,
            "peek": self.do_peek,
            "trade": self.do_trade,
        }[action["kind"]](self.turn, action.get("place", 0))
        self.turn = 1 - self.turn

    def do_pass(self, seat: int, place: int) -> None:
        self.turns += 1
        self.announce("passed", {"player": seat})

    def do_light(self, seat: int, place: int) -> None:
        self.turns += 1
        card = self.take(seat, place)
        self.lit[seat].append(card)
        self.announce("lit", {"player": seat, "place": place, "card": card})

    def do_burn(self, seat: int, place: int) -> None:
        self.turns += 1
        old, new = self.take(seat, place), self.deck.pop()
        self.burned.append(old)
        self.hands[seat][place] = new
        self.known[seat][place] = {seat}
        self.announce("burned", {"player": seat, "place": place, "card": old})
        self.tell_drawn(seat, place, new)

    def tell_drawn(self, seat: int, place: int, card: int) -> None:
        self.emit("drawn", {"place": place, "card": card}, visible_to=[seat])

    def do_peek(self, seat: int, place: int) -> None:
        self.turns += 1
        self.known[1 - seat][place].add(seat)
        self.announce("peeked", {"player": seat, "place": place})
        self.tell_seen(seat, place)

    def tell_seen(self, seat: int, place: int) -> None:
        card = self.hands[1 - seat][place]
        self.emit("seen", {"place": place, "card": card}, visible_to=[seat])

    def do_trade(self, seat: int, place: int) -> None:
        self.turns += 1
        a, b = self.hands
        a[place], b[place] = b[place], a[place]
        self.announce("traded", {"player": seat, "place": place})
        for owner in (0, 1):
            self.known[owner][place] = {0, 1}
            card = self.hands[owner][place]
            self.emit("received", {"place": place, "card": card}, visible_to=[owner])

    def take(self, seat: int, place: int) -> int:
        card = self.hands[seat][place]
        if card is None:
            message = f"place {place} is empty"
            raise ValueError(message)
        self.hands[seat][place] = None
        return card

    @override
    def is_over(self) -> bool:
        return bool(self.out) or self.turns >= 2 * self.config.rounds

    @override
    def outcome(self) -> Outcome:
        scores = [-1 if seat in self.out else sum(self.lit[seat]) for seat in (0, 1)]
        return Outcome(scores=tuple(scores), reason="finished" if self.is_over() else "stopped")

    @override
    def state(self) -> dict[str, object]:
        return {
            "hands": [
                [
                    None if card is None else hidden(card, self.known[seat][place])
                    for place, card in enumerate(self.hands[seat])
                ]
                for seat in (0, 1)
            ],
            "deck": hidden(self.deck, []),
            "deck_size": len(self.deck),
            "lit": self.lit,
            "burned": self.burned,
            "turns": self.turns,
            "turn": self.turn,
            "out": sorted(self.out),
            "news": self.news,
        }


GOODS = ("fish", "rope", "salt")


class HarbourConfig(InputModel):
    """The settings of `Harbour`."""

    rounds: int = Field(default=5, ge=1, le=20, description="Rounds in a match.")


class Harbour(Environment[HarbourConfig]):
    """Three players ship crates at the same time, from a hold that the others cannot see.

    A crate earns the price of its goods, less one for every crate of the same goods that arrived.
    A bot that fails pays a fine. A player who forfeits is out, and the others play on.
    """

    properties: ClassVar[Properties] = Properties(
        name="harbour",
        rules_version=1,
        min_players=3,
        max_players=3,
        handles_faults=True,
        max_steps=60,
    )
    fines: ClassVar[Mapping[str, int]] = {
        "timeout": 1,
        "invalid": 2,
        "error": 2,
        "crash": 2,
        "protocol": 3,
        "limit_exceeded": 3,
    }

    @override
    def setup(self) -> None:
        holds = self.rng.stream("holds")
        self.stock = [{good: holds.randint(1, 3) for good in GOODS} for _ in range(self.players)]
        self.money = [0] * self.players
        self.out: set[int] = set()
        self.round = 0
        self.news: list[dict[str, object]] = []
        self.set_prices()

    def announce(self, kind: str, payload: dict[str, object]) -> None:
        """Tell everybody, and show it in the state until the next step."""
        self.news.append({"kind": kind, **payload})
        self.emit(kind, payload)

    def set_prices(self) -> None:
        self.prices = {good: self.rng.stream("prices").randint(4, 9) for good in GOODS}
        self.announce("prices", {"round": self.round, "prices": self.prices})

    def present(self) -> list[int]:
        return [seat for seat in range(self.players) if seat not in self.out]

    @override
    def to_act(self) -> dict[int, str]:
        return dict.fromkeys(self.present(), "ship")

    @override
    def observe(self, seat: int) -> dict[str, object]:
        return {
            "round": self.round,
            "prices": self.prices,
            "stock": self.stock[seat],
            "money": self.money[seat],
            "present": self.present(),
        }

    @override
    def legal(self, seat: int) -> list[LegalAction]:
        return [allow("rest"), allow_any("ship")]

    @override
    def default_action(self, seat: int) -> dict[str, object]:
        goods = [good for good in GOODS if self.stock[seat][good]]
        if not goods:
            return {"kind": "rest"}
        return {"kind": "ship", "orders": [{"good": goods[0], "count": 1}]}

    @override
    def refuse(self, seat: int, action: Action) -> str | None:
        orders = action.get("orders")
        if len(action) != 2 or not isinstance(orders, list) or not 1 <= len(orders) <= len(GOODS):
            return "ship needs orders, a list of 1 to 3, and nothing else"
        used: list[str] = []
        for order in orders:
            if not isinstance(order, dict) or set(order) != {"good", "count"}:
                return "an order needs good and count, and nothing else"
            good, count = order["good"], order["count"]
            if good not in GOODS or good in used:
                return "good must be fish, rope or salt, and each only once"
            used.append(good)
            if type(count) is not int or count < 1:
                return "count must be a whole number from 1"
            if count > self.stock[seat][good]:
                return self.too_many(seat, good)
        return None

    def too_many(self, seat: int, good: str) -> str:
        return f"you have {self.stock[seat][good]} crates of {good}"

    @override
    def apply(self, turn: Turn) -> None:
        self.news = []
        for seat in sorted(turn.forfeits):
            self.out.add(seat)
            self.announce("left", {"player": seat})
        for seat, fault in sorted(turn.faults.items()):
            fine = self.fines[fault]
            self.money[seat] = max(0, self.money[seat] - fine)
            self.announce("fined", {"player": seat, "fault": fault, "fine": fine})
        shipped = {
            seat: action["orders"]
            for seat, action in sorted(turn.actions.items())
            if action["kind"] == "ship"
        }
        totals = dict.fromkeys(GOODS, 0)
        for seat, orders in shipped.items():
            for order in orders:
                self.stock[seat][order["good"]] -= order["count"]
                totals[order["good"]] += order["count"]
        for seat, orders in shipped.items():
            self.money[seat] += sum(
                order["count"] * max(0, self.prices[order["good"]] - totals[order["good"]])
                for order in orders
            )
        self.announce("unloaded", {"totals": totals})
        self.round += 1
        if self.is_over():
            self.announce("counted", {"money": self.money})
            return
        for seat in self.present():
            good = self.restock(seat)
            self.stock[seat][good] += 1
            self.emit("restocked", {"good": good}, visible_to=[seat])
        self.set_prices()

    def restock(self, seat: int) -> str:
        return self.rng.stream("restock").choice(GOODS)

    @override
    def is_over(self) -> bool:
        return self.round >= self.config.rounds or len(self.present()) < 2

    def scores(self) -> list[int]:
        return [-1 if seat in self.out else self.money[seat] for seat in range(self.players)]

    @override
    def outcome(self) -> Outcome:
        scores = self.scores()
        ranks = tuple(1 + sum(other > score for other in scores) for score in scores)
        reason = "finished" if self.is_over() else "stopped"
        return Outcome(scores=tuple(scores), ranks=ranks, reason=reason)

    @override
    def state(self) -> dict[str, object]:
        return {
            "round": self.round,
            "prices": self.prices,
            "stock": [hidden(stock, [seat]) for seat, stock in enumerate(self.stock)],
            "money": self.money
            if self.is_over()
            else [hidden(money, [seat]) for seat, money in enumerate(self.money)],
            "present": self.present(),
            "news": self.news,
        }


class CausewayConfig(InputModel):
    """The settings of `Causeway`."""

    length: int = Field(default=20, ge=5, le=100, description="Paces from one end to the other.")


class Causeway(Environment[CausewayConfig]):
    """Two players take turns to cross a causeway. Nothing is hidden.

    A turn is one of: walk, wade, lay stones or rest. After wading, the same player plants a flag.
    The match ends when somebody is across, or after 24 turns.
    """

    properties: ClassVar[Properties] = Properties(
        name="causeway", rules_version=1, min_players=2, max_players=2, max_steps=60
    )
    colours: ClassVar[tuple[str, ...]] = ("amber", "blue", "coral", "green", "ivory", "plum")

    @override
    def setup(self) -> None:
        self.places = [0, 0]
        self.effort_spent = [0, 0]
        self.stones = [[1, 2, 3, 4] for _ in (0, 1)]
        self.rests = [2, 2]
        self.flags: list[list[str]] = [[], []]
        self.turns_left = 24
        self.phase = "move"
        self.out: set[int] = set()
        self.turn = self.rng.stream("first").randint(0, 1)
        self.emit("started", {"player": self.turn})

    @override
    def to_act(self) -> dict[int, str]:
        return {self.turn: self.phase}

    @override
    def observe(self, seat: int) -> dict[str, object]:
        return self.state()

    @override
    def legal(self, seat: int) -> list[LegalAction]:
        if self.phase == "flag":
            return [allow("flag", colour=one_of(self.colours))]
        rules = [
            allow("walk", paces=integer(1, 6)),
            allow("wade", depth=number(0, 1.5)),
        ]
        if stones := self.stones[seat]:
            rules.append(allow("lay", stones=some_of(stones, at_least=1, at_most=2)))
        if self.rests[seat]:
            rules.append(allow("rest"))
        return rules

    @override
    def apply(self, turn: Turn) -> None:
        if turn.forfeits:
            self.out |= turn.forfeits
            self.emit("left", {"player": self.turn})
            return
        action = turn.actions[self.turn]
        {
            "walk": self.do_walk,
            "wade": self.do_wade,
            "lay": self.do_lay,
            "rest": self.do_rest,
            "flag": self.do_flag,
        }[action["kind"]](self.turn, action)

    def move(self, seat: int, paces: int) -> None:
        self.places[seat] = min(self.config.length, self.places[seat] + paces)
        self.emit("moved", {"player": seat, "paces": paces})

    def effort(self, paces: int) -> int:
        return (0, 1, 2, 3, 5, 7, 9)[paces]

    def wading(self, depth: float) -> int:
        """Shallow, middling or deep. The deepest water counts as deep."""
        return (3, 2, 1)[min(2, int(depth * 2))]

    def do_walk(self, seat: int, action: Action) -> None:
        self.effort_spent[seat] += self.effort(action["paces"])
        self.move(seat, action["paces"])
        self.end_turn()

    def do_wade(self, seat: int, action: Action) -> None:
        self.move(seat, self.wading(action["depth"]))
        self.phase = "flag"

    def do_flag(self, seat: int, action: Action) -> None:
        self.flags[seat].append(action["colour"])
        self.emit("flagged", {"player": seat, "colour": action["colour"]})
        self.phase = "move"
        self.end_turn()

    def do_lay(self, seat: int, action: Action) -> None:
        stones: list[int] = action["stones"]
        self.stones[seat] = [stone for stone in self.stones[seat] if stone not in stones]
        self.move(seat, max(stones))
        self.end_turn()

    def do_rest(self, seat: int, action: Action) -> None:
        self.rests[seat] -= 1
        self.emit("rested", {"player": seat})
        self.end_turn()

    def tide(self) -> int:
        return self.rng.stream("tide").randint(0, 1)

    def end_turn(self) -> None:
        self.turns_left -= 1
        if self.is_over():
            return
        by = min(self.tide(), self.places[self.turn])
        self.places[self.turn] -= by
        self.emit("tide", {"player": self.turn, "by": by})
        self.turn = 1 - self.turn

    @override
    def is_over(self) -> bool:
        return bool(self.out) or self.turns_left == 0 or max(self.places) == self.config.length

    @override
    def outcome(self) -> Outcome:
        scores = [
            -1
            if seat in self.out
            else 2 * self.places[seat] - self.effort_spent[seat] + len(set(self.flags[seat]))
            for seat in (0, 1)
        ]
        return Outcome(scores=tuple(scores), reason="finished" if self.is_over() else "stopped")

    @override
    def state(self) -> dict[str, object]:
        return {
            "places": self.places,
            "effort": self.effort_spent,
            "stones": self.stones,
            "rests": self.rests,
            "flags": self.flags,
            "turns_left": self.turns_left,
            "phase": self.phase,
            "turn": self.turn,
            "out": sorted(self.out),
        }


CORRECT: tuple[GameClass, ...] = (Lanterns, Harbour, Causeway)


# answers


class StateKeyedBySeat(Harbour):
    """The state has a dictionary whose keys are seat numbers and not text."""

    @override
    def state(self) -> dict[str, object]:
        return {**super().state(), "left": dict.fromkeys(self.present(), "here")}


class BestOfNoCards(Lanterns):
    """`observe` fails when the player has no lantern left, because `max` gets an empty list."""

    @override
    def observe(self, seat: int) -> dict[str, object]:
        best = max(card for card in self.hands[seat] if card is not None)
        return {**super().observe(seat), "best": best}


class DefaultAlwaysRests(Causeway):
    """The default action is to rest, also when that is not legal."""

    @override
    def default_action(self, seat: int) -> dict[str, object]:
        return {"kind": "rest"}


class ToldToNextSeat(Lanterns):
    """A private event also goes to the next seat, which does not exist after the last player."""

    @override
    def tell_seen(self, seat: int, place: int) -> None:
        card = self.hands[1 - seat][place]
        self.emit("seen", {"place": place, "card": card}, visible_to=[seat, seat + 1])


class NobodyAsked(Causeway):
    """Nobody is asked to act when a player is one pace from the end, but the match goes on."""

    @override
    def to_act(self) -> dict[int, str]:
        return super().to_act() if max(self.places) < self.config.length - 1 else {}


# repeatable


class PythonRandom(Causeway):
    """The tide comes from Python's own random numbers."""

    @override
    def tide(self) -> int:
        return int(random.random() * 2)  # noqa: S311  # reason: this mistake is what the game is for


class ColoursInSetOrder(Causeway):
    """The colours come from a set of text, so their order changes with the hash seed."""

    @override
    def legal(self, seat: int) -> list[LegalAction]:
        if self.phase == "flag":
            return [allow("flag", colour=one_of(list(set(self.colours))))]
        return super().legal(seat)


class RestockByHash(Harbour):
    """The new crate depends on `hash` of a text, which changes with the hash seed."""

    @override
    def restock(self, seat: int) -> str:
        return GOODS[hash(f"round {self.round}, player {seat}") % len(GOODS)]


class AddressInDebug(Lanterns):
    """A debug message prints the game object, with its address in memory."""

    @override
    def do_trade(self, seat: int, place: int) -> None:
        super().do_trade(seat, place)
        self.debug(f"trade in {object.__repr__(self)}")


class ClockInObservation(Harbour):
    """The observation holds the time of day."""

    @override
    def observe(self, seat: int) -> dict[str, object]:
        return {**super().observe(seat), "asked_at": time.time()}


# questions


class SortsHandInPlace(Lanterns):
    """`observe` sorts the player's real hand, so the lanterns change places."""

    @override
    def observe(self, seat: int) -> dict[str, object]:
        self.hands[seat].sort(key=lambda card: card or 0)
        return super().observe(seat)


class CountsLooks(Harbour):
    """`observe` counts how often it was called, and shows the count."""

    looks: int = 0

    @override
    def observe(self, seat: int) -> dict[str, object]:
        self.looks += 1
        return {**super().observe(seat), "looks": self.looks}


class BonusInOutcome(Harbour):
    """`outcome` adds the closing bonus to the real money, so each call pays it again."""

    @override
    def outcome(self) -> Outcome:
        for seat in self.present():
            self.money[seat] += self.stock[seat]["salt"]
        return super().outcome()


class FinesInRefuse(Harbour):
    """`refuse` takes money for a bad order. The reason is the same, but the match changes."""

    @override
    def refuse(self, seat: int, action: Action) -> str | None:
        reason = super().refuse(seat, action)
        if reason is not None:
            self.money[seat] -= 1
        return reason


class LegalTurnsDeck(Lanterns):
    """`legal` looks at the top of the deck, and puts the lantern back at the bottom."""

    @override
    def legal(self, seat: int) -> list[LegalAction]:
        if self.deck:
            self.deck.insert(0, self.deck.pop())
        return super().legal(seat)


# legal


class OnePaceTooMany(Causeway):
    """The range for a walk ends at 7, but the table of effort ends at 6."""

    @override
    def legal(self, seat: int) -> list[LegalAction]:
        rules = super().legal(seat)
        return [
            allow("walk", paces=integer(1, 7)) if rule.kind == "walk" else rule for rule in rules
        ]


class DeepestWater(Causeway):
    """Wading at exactly the greatest depth fails. Every smaller depth works."""

    @override
    def wading(self, depth: float) -> int:
        return (3, 2, 1)[int(depth * 2)]


class NoStones(Causeway):
    """The rule for stones allows an empty list, which `max` cannot take."""

    @override
    def legal(self, seat: int) -> list[LegalAction]:
        rules = super().legal(seat)
        return [
            allow("lay", stones=some_of(self.stones[seat], at_most=2)) if r.kind == "lay" else r
            for r in rules
        ]


class ForgottenPace(Causeway):
    """The table of effort leaves out 5, which is inside the range and not at an end."""

    @override
    def effort(self, paces: int) -> int:
        return {1: 1, 2: 2, 3: 3, 4: 5, 6: 9}[paces]


class UnknownKind(Lanterns):
    """From the third turn on, `legal` offers `swap`, a kind that `apply` does not know."""

    @override
    def legal(self, seat: int) -> list[LegalAction]:
        rules = super().legal(seat)
        return [*rules, allow("swap", place=integer(0, 2))] if self.turns >= 2 else rules


# refuse


class OrdersMissing(Harbour):
    """`refuse` fails when the action has no `orders`."""

    @override
    def refuse(self, seat: int, action: Action) -> str | None:
        if not isinstance(action["orders"], list):
            return "orders must be a list"
        return super().refuse(seat, action)


class CountIsText(Harbour):
    """`refuse` compares the count before it checks the type, so text makes it fail."""

    @override
    def refuse(self, seat: int, action: Action) -> str | None:
        orders = action.get("orders")
        if isinstance(orders, list):
            for order in orders:
                if isinstance(order, dict) and order.get("count", 1) < 1:
                    return "count must be a whole number from 1"
        return super().refuse(seat, action)


class GoodIsList(Harbour):
    """`refuse` looks for the goods in a set, which fails for a list or an object."""

    @override
    def refuse(self, seat: int, action: Action) -> str | None:
        orders = action.get("orders")
        if isinstance(orders, list):
            for order in orders:
                if isinstance(order, dict) and order.get("good") not in {*GOODS}:
                    return "good must be fish, rope or salt"
        return super().refuse(seat, action)


class ExtraFieldAccepted(Harbour):
    """`refuse` lets an unknown extra field through, and `apply` passes it on as an argument."""

    @override
    def refuse(self, seat: int, action: Action) -> str | None:
        known = {key: value for key, value in action.items() if key in {"kind", "orders"}}
        return super().refuse(seat, known)

    @override
    def apply(self, turn: Turn) -> None:
        for seat, action in turn.actions.items():
            self.note(seat, **action)
        super().apply(turn)

    def note(self, seat: int, *, kind: str, orders: list[dict[str, object]] | None = None) -> None:
        self.debug(f"player {seat} chose {kind} with {len(orders or [])} orders")


class GoodNotChecked(Harbour):
    """`refuse` lets an order for unknown goods through, and `apply` then fails."""

    @override
    def refuse(self, seat: int, action: Action) -> str | None:
        orders = action.get("orders")
        if isinstance(orders, list) and orders:
            goods = [order.get("good") for order in orders if isinstance(order, dict)]
            if len(goods) == len(orders) and not any(good in GOODS for good in goods):
                return None
        return super().refuse(seat, action)


# ends


class TurnsNotCounted(Lanterns):
    """Passing does not count as a turn, so two players with no lanterns pass for ever."""

    @override
    def do_pass(self, seat: int, place: int) -> None:
        self.announce("passed", {"player": seat})


class ColourTaken(Causeway):
    """A colour can be planted once, but the player is asked again for ever when none is left."""

    colours: ClassVar[tuple[str, ...]] = ("amber", "blue")

    @override
    def do_flag(self, seat: int, action: Action) -> None:
        if action["colour"] in self.flags[0] + self.flags[1]:
            self.emit("colour_taken", {"player": seat})
            return
        super().do_flag(seat, action)


class UntilHoldIsEmpty(Harbour):
    """The match lasts until all the holds are empty, but every round puts a crate in each."""

    @override
    def is_over(self) -> bool:
        empty = not any(any(stock.values()) for stock in self.stock)
        return len(self.present()) < 2 or empty


class PeekingIsFree(Lanterns):
    """A peek does not count as a turn, and whoever has peeked may only peek again."""

    @override
    def legal(self, seat: int) -> list[LegalAction]:
        rival = 1 - seat
        seen = [place for place in self.filled(rival) if seat in self.known[rival][place]]
        return [allow("peek", place=one_of(seen))] if seen else super().legal(seat)

    @override
    def do_peek(self, seat: int, place: int) -> None:
        super().do_peek(seat, place)
        self.turns -= 1


# score


class NoScoreYet(Causeway):
    """`outcome` fails until the match is over."""

    @override
    def outcome(self) -> Outcome:
        if not self.is_over():
            message = "the match is not over"
            raise RuntimeError(message)
        return super().outcome()


class ScoresOfThoseWhoLit(Lanterns):
    """A player who has not lit a lantern yet has no score."""

    @override
    def outcome(self) -> Outcome:
        return Outcome(scores=tuple(sum(lit) for lit in self.lit if lit), reason="finished")


class RanksWithoutGaps(Harbour):
    """After a tie the ranks go on without a gap: 1, 1, 2 in place of 1, 1, 3."""

    @override
    def outcome(self) -> Outcome:
        scores = self.scores()
        order = sorted(set(scores), reverse=True)
        ranks = tuple(1 + order.index(score) for score in scores)
        return Outcome(scores=tuple(scores), ranks=ranks, reason="finished")


class MeanOfNoRounds(Harbour):
    """The score is a mean for each round, which fails before the first round is played."""

    @override
    def outcome(self) -> Outcome:
        means = tuple(score / self.round for score in self.scores())
        return Outcome(scores=means, reason="finished")


# forfeits


class AsksThoseWhoLeft(Harbour):
    """A player who forfeited is asked to act again."""

    @override
    def to_act(self) -> dict[int, str]:
        return dict.fromkeys(range(self.players), "ship")


class NoScoreForThoseWhoLeft(Harbour):
    """The result leaves out the score of a player who forfeited."""

    @override
    def outcome(self) -> Outcome:
        scores = tuple(self.money[seat] for seat in self.present())
        return Outcome(scores=scores or (0,), reason="finished")


class NobodyLeft(Harbour):
    """Announcing the leader fails if the last players forfeit in the same step."""

    @override
    def apply(self, turn: Turn) -> None:
        super().apply(turn)
        if self.is_over():
            leader = max(self.present(), key=lambda seat: self.money[seat])
            self.announce("leader", {"player": leader})


class FaultWithoutFine(Harbour):
    """The table of fines leaves out one fault, `limit_exceeded`."""

    fines: ClassVar[Mapping[str, int]] = {"timeout": 1, "invalid": 2, "crash": 2, "protocol": 3}


class LeavesBeforeFlag(Causeway):
    """A forfeit is handled when moving, but not when the same player must plant a flag."""

    @override
    def apply(self, turn: Turn) -> None:
        if self.phase == "flag":
            self.do_flag(self.turn, turn.actions[self.turn])
        else:
            super().apply(turn)


# separate


class SharedPile(Lanterns):
    """The burned lanterns are in a class attribute, which every match adds to."""

    pile: ClassVar[list[int]] = []

    @override
    def setup(self) -> None:
        super().setup()
        self.burned = self.pile


class SharedPileCleared(Lanterns):
    """The shared pile is emptied by `setup`, so only matches that overlap disturb each other."""

    pile: ClassVar[list[int]] = []

    @override
    def setup(self) -> None:
        super().setup()
        self.pile.clear()
        self.burned = self.pile


PRICES_BY_ROUND: dict[int, dict[str, int]] = {}


class PricesRemembered(Harbour):
    """The prices are kept in a global dictionary by round, and later matches use them again."""

    @override
    def set_prices(self) -> None:
        super().set_prices()
        self.prices = PRICES_BY_ROUND.setdefault(self.round, self.prices)


class SharedRests(Causeway):
    """The rests left are on the class. `setup` makes a new list, which older matches then use."""

    rests_left: ClassVar[list[int]] = []

    @override
    def setup(self) -> None:
        super().setup()
        type(self).rests_left = [2, 2]

    @override
    def apply(self, turn: Turn) -> None:
        self.rests = self.rests_left
        super().apply(turn)


# secrets


class DrawnToEverybody(Lanterns):
    """The event for a drawn lantern has no `visible_to`, so the rival sees it as well."""

    @override
    def tell_drawn(self, seat: int, place: int, card: int) -> None:
        self.emit("drawn", {"place": place, "card": card})


class PeekOnlyAtHigh(Lanterns):
    """The legal rules offer a peek only at the rival's high lanterns, which reveals them."""

    @override
    def peekable(self, seat: int) -> list[int]:
        rival = self.hands[1 - seat]
        return [place for place in super().peekable(seat) if (rival[place] or 0) > 7]


class QueueFromThirdRound(Harbour):
    """From the third round, the length of a list of zeros is the number of the rivals' crates."""

    @override
    def observe(self, seat: int) -> dict[str, object]:
        seen = super().observe(seat)
        if self.round >= 2:
            rivals = [other for other in self.present() if other != seat]
            seen["queue"] = [0] * sum(sum(self.stock[rival].values()) for rival in rivals)
        return seen


class ReasonCountsAll(Harbour):
    """The reason for refusing too many crates tells how many all the players have together."""

    @override
    def too_many(self, seat: int, good: str) -> str:
        return f"there are only {sum(stock[good] for stock in self.stock)} crates of {good}"


class DefaultKnowsRival(Lanterns):
    """The default action burns a lantern if the rival holds a higher one, which nobody told."""

    @override
    def default_action(self, seat: int) -> Mapping[str, object] | None:
        mine = max((card or 0 for card in self.hands[seat]), default=0)
        theirs = max((card or 0 for card in self.hands[1 - seat]), default=0)
        if mine and self.deck and theirs > mine:
            return {"kind": "burn", "place": self.filled(seat)[0]}
        return super().default_action(seat)


# markers


class DeckNotMarked(Lanterns):
    """The state shows the deck to everybody."""

    @override
    def state(self) -> dict[str, object]:
        return {**super().state(), "deck": self.deck}


class PeekLastsAfterBurn(Lanterns):
    """After a burn, the new lantern stays marked for a rival who had only seen the old one."""

    @override
    def do_burn(self, seat: int, place: int) -> None:
        seen_by = self.known[seat][place]
        super().do_burn(seat, place)
        self.known[seat][place] = seen_by


class CratesCounted(Harbour):
    """The state shows how many crates each player has, which the others were never told."""

    @override
    def state(self) -> dict[str, object]:
        return {**super().state(), "crates": [sum(stock.values()) for stock in self.stock]}


class RevealedAtTheEnd(Lanterns):
    """The last state shows both hands to everybody, but no event tells the players."""

    @override
    def state(self) -> dict[str, object]:
        state = super().state()
        return {**state, "hands": self.hands} if self.is_over() else state


class SecondHandNotTold(Lanterns):
    """The second player's hand is marked as known to them before they are told of it."""

    @override
    def tell_hands(self) -> None:
        self.emit("dealt", {"hand": self.hands[self.turn]}, visible_to=[self.turn])


# speed


class SlowTide(Causeway):
    """Every turn sleeps for longer than the game's own limit."""

    properties: ClassVar[Properties] = Causeway.properties.model_copy(update={"max_step_ms": 10})

    @override
    def tide(self) -> int:
        time.sleep(0.03)
        return super().tide()


class SlowTrade(Lanterns):
    """Only a trade is slow."""

    properties: ClassVar[Properties] = Lanterns.properties.model_copy(update={"max_step_ms": 10})

    @override
    def do_trade(self, seat: int, place: int) -> None:
        super().do_trade(seat, place)
        time.sleep(0.03)


class SlowLastScore(Harbour):
    """Only the last step is slow, because `outcome` is."""

    properties: ClassVar[Properties] = Harbour.properties.model_copy(update={"max_step_ms": 10})

    @override
    def outcome(self) -> Outcome:
        time.sleep(0.03)
        return super().outcome()


BROKEN: dict[str, tuple[GameClass, ...]] = {
    "answers": (StateKeyedBySeat, BestOfNoCards, DefaultAlwaysRests, ToldToNextSeat, NobodyAsked),
    "repeatable": (
        PythonRandom,
        ColoursInSetOrder,
        RestockByHash,
        AddressInDebug,
        ClockInObservation,
    ),
    "questions": (SortsHandInPlace, CountsLooks, BonusInOutcome, FinesInRefuse, LegalTurnsDeck),
    "legal": (OnePaceTooMany, DeepestWater, NoStones, ForgottenPace, UnknownKind),
    "refuse": (OrdersMissing, CountIsText, GoodIsList, ExtraFieldAccepted, GoodNotChecked),
    "ends": (TurnsNotCounted, ColourTaken, UntilHoldIsEmpty, PeekingIsFree),
    "score": (NoScoreYet, ScoresOfThoseWhoLit, RanksWithoutGaps, MeanOfNoRounds),
    "forfeits": (
        AsksThoseWhoLeft,
        NoScoreForThoseWhoLeft,
        NobodyLeft,
        FaultWithoutFine,
        LeavesBeforeFlag,
    ),
    "separate": (SharedPile, SharedPileCleared, PricesRemembered, SharedRests),
    "secrets": (
        DrawnToEverybody,
        PeekOnlyAtHigh,
        QueueFromThirdRound,
        ReasonCountsAll,
        DefaultKnowsRival,
    ),
    "markers": (
        DeckNotMarked,
        PeekLastsAfterBurn,
        CratesCounted,
        RevealedAtTheEnd,
        SecondHandNotTold,
    ),
    "speed": (SlowTide, SlowTrade, SlowLastScore),
}
"""The broken games, by the code of the check that must catch them."""

ALSO: dict[GameClass, set[str]] = {
    BestOfNoCards: {"legal"},
    # The bytes differ between any two runs, whatever the reason for the second run.
    PythonRandom: {"questions", "separate"},
    AddressInDebug: {"questions", "separate"},
    ClockInObservation: {"questions", "separate", "secrets"},
    # The lanterns move, but the record of who has seen which place does not.
    SortsHandInPlace: {"markers"},
    # What an earlier or overlapping match leaves behind can appear in any repeated run.
    SharedPile: {"repeatable", "questions", "markers"},
    SharedPileCleared: {"repeatable", "questions", "markers"},
    PricesRemembered: {"repeatable", "questions"},
    SharedRests: {"repeatable", "questions", "markers"},
    NoScoreForThoseWhoLeft: {"answers", "score"},
    # The mistake may first show in a match in which somebody has left.
    GoodNotChecked: {"answers", "forfeits"},
    ScoresOfThoseWhoLit: {"answers", "forfeits"},
    # A match that does not end, does not end after a forfeit either.
    **{game: {"forfeits"} for game in BROKEN["ends"]},
    # A wrong result ends every kind of match.
    RanksWithoutGaps: {"answers", "forfeits", "refuse"},
    # A method fails or an answer is wrong, which is also a mistake of the code `answers`.
    **{
        game: {"answers", "forfeits"}
        for game in (
            *BROKEN["legal"],
            *(game for game in BROKEN["refuse"] if game is not GoodNotChecked),
            *(
                game
                for game in BROKEN["score"]
                if game not in {ScoresOfThoseWhoLit, RanksWithoutGaps}
            ),
            AsksThoseWhoLeft,
            NobodyLeft,
            FaultWithoutFine,
            LeavesBeforeFlag,
        )
    },
}
"""Other codes that are acceptable for the same mistake, besides its own."""
