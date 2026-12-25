"""More games to examine the game checker, from a review that looked for what it missed.

`MORE_CORRECT` holds games of other shapes, which it must not accuse. `MORE_BROKEN` holds games with
one mistake each, by the code of the check that must catch it. Most of these mistakes show only
after a bot has failed, late in a match, or because of what another player did.
"""

from typing import ClassVar, override

from ergodiac.core.env import (
    Action,
    Environment,
    LegalAction,
    NoConfig,
    Outcome,
    Properties,
    Turn,
    allow,
    allow_any,
    hidden,
    integer,
    one_of,
)
from ergodiac.core.env.game import GameClass

# The correct games.


class Tally(Environment[NoConfig]):
    """Players with one hidden card each take turns to add a number to their points."""

    properties: ClassVar[Properties] = Properties(
        name="tally", rules_version=1, min_players=3, max_players=4, max_steps=100
    )
    length: ClassVar[int] = 8

    @override
    def setup(self) -> None:
        deck = list(range(20))
        self.rng.stream("deck").shuffle(deck)
        self.cards = deck[: self.players]
        self.deck = deck[self.players :]
        self.time = 0
        self.turn = 0
        self.out: set[int] = set()
        self.points = [0] * self.players

    @override
    def to_act(self) -> dict[int, str]:
        return {self.turn: "add"}

    @override
    def observe(self, seat: int) -> dict[str, object]:
        return {
            "card": self.cards[seat],
            "time": self.time,
            "points": self.points,
            "out": sorted(self.out),
        }

    @override
    def legal(self, seat: int) -> list[LegalAction]:
        return [allow("add", points=integer(0, 3))]

    @override
    def apply(self, turn: Turn) -> None:
        for seat in sorted(turn.forfeits):
            self.out.add(seat)
            self.emit("left", {"player": seat})
        for seat, action in turn.actions.items():
            self.points[seat] += action["points"]
        self.emit("moved", {"player": self.turn, "points": self.points})
        self.time += 1
        self.next_turn()
        if self.is_over():
            self.show()

    def next_turn(self) -> None:
        for _ in range(self.players):
            self.turn = (self.turn + 1) % self.players
            if self.turn not in self.out:
                return

    def show(self) -> None:
        self.emit("cards", {"cards": self.cards, "deck": self.deck})

    @override
    def is_over(self) -> bool:
        return self.time >= self.length or len(self.out) >= self.players - 1

    @override
    def outcome(self) -> Outcome:
        scores = [-1 if seat in self.out else points for seat, points in enumerate(self.points)]
        return Outcome(scores=tuple(scores), reason="finished")

    @override
    def state(self) -> dict[str, object]:
        cards: object = self.cards
        deck: object = self.deck
        if not self.is_over():
            cards = [hidden(card, [seat]) for seat, card in enumerate(self.cards)]
            deck = hidden(self.deck, [])
        return {
            "cards": cards,
            "deck": deck,
            "time": self.time,
            "turn": self.turn,
            "points": self.points,
            "out": sorted(self.out),
        }


class Duel(Environment[NoConfig]):
    """A die decides whether a blow lands. All hear the roll, but the state does not keep it."""

    properties: ClassVar[Properties] = Properties(
        name="duel", rules_version=1, min_players=2, max_players=2
    )

    @override
    def setup(self) -> None:
        self.health = [3, 3]
        self.turn = 0
        self.time = 0

    @override
    def to_act(self) -> dict[int, str]:
        return {self.turn: "blow"}

    @override
    def observe(self, seat: int) -> dict[str, object]:
        return {"health": self.health}

    @override
    def legal(self, seat: int) -> list[LegalAction]:
        return [allow("hit"), allow("wait")]

    @override
    def apply(self, turn: Turn) -> None:
        self.time += 1
        if turn.forfeits:
            self.health[self.turn] = 0
            return
        if turn.actions[self.turn]["kind"] == "hit":
            roll = self.rng.stream("dice").randint(1, 6)
            self.health[1 - self.turn] -= roll >= 4
            self.emit("rolled", {"player": self.turn, "roll": roll})
        self.turn = 1 - self.turn

    @override
    def is_over(self) -> bool:
        return min(self.health) <= 0 or self.time >= 100

    @override
    def outcome(self) -> Outcome:
        return Outcome(scores=tuple(self.health), reason="fought")

    @override
    def state(self) -> dict[str, object]:
        return {"health": self.health, "turn": self.turn, "time": self.time}


class Roles(Environment[NoConfig]):
    """One is the hunter and one is the hare, so a player can work out the other's hidden role."""

    properties: ClassVar[Properties] = Properties(
        name="roles", rules_version=1, min_players=2, max_players=2
    )

    @override
    def setup(self) -> None:
        self.roles = ["hunter", "hare"]
        self.rng.stream("roles").shuffle(self.roles)
        self.spots: list[int] | None = None

    @override
    def to_act(self) -> dict[int, str]:
        return {0: "go", 1: "go"}

    @override
    def observe(self, seat: int) -> dict[str, object]:
        return {"role": self.roles[seat]}

    @override
    def legal(self, seat: int) -> list[LegalAction]:
        return [allow("go", to=integer(0, 3))]

    @override
    def apply(self, turn: Turn) -> None:
        self.spots = [
            turn.actions[seat]["to"] if seat in turn.actions else -1 - seat for seat in (0, 1)
        ]
        self.emit("met", {"spots": self.spots, "roles": self.roles})

    @override
    def is_over(self) -> bool:
        return self.spots is not None

    @override
    def outcome(self) -> Outcome:
        if self.spots is None:
            return Outcome(scores=(0, 0), reason="unfinished")
        met = self.spots[0] == self.spots[1]
        scores = [
            int(met == (role == "hunter")) if spot >= 0 else -1
            for role, spot in zip(self.roles, self.spots, strict=True)
        ]
        return Outcome(scores=tuple(scores), reason="met")

    @override
    def state(self) -> dict[str, object]:
        roles: object = self.roles
        if self.spots is None:
            roles = [hidden(role, [seat]) for seat, role in enumerate(self.roles)]
        return {"roles": roles, "spots": self.spots}


class Solo(Environment[NoConfig]):
    """One player. The roll is hidden from the audience only."""

    properties: ClassVar[Properties] = Properties(
        name="solo", rules_version=1, min_players=1, max_players=1
    )

    @override
    def setup(self) -> None:
        self.time = 0
        self.total = 0
        self.out = False
        self.roll()

    def roll(self) -> None:
        self.die = self.rng.stream("dice").randint(1, 6)

    @override
    def to_act(self) -> dict[int, str]:
        return {0: "keep"}

    @override
    def observe(self, seat: int) -> dict[str, object]:
        return {"die": self.die, "total": self.total}

    @override
    def legal(self, seat: int) -> list[LegalAction]:
        return [allow("keep"), allow("skip")]

    @override
    def apply(self, turn: Turn) -> None:
        self.time += 1
        self.out = bool(turn.forfeits)
        if not self.out and turn.actions[0]["kind"] == "keep":
            self.total += self.die
        self.emit("kept", {"total": self.total})
        if not self.is_over():
            self.roll()

    @override
    def is_over(self) -> bool:
        return self.out or self.time >= 6

    @override
    def outcome(self) -> Outcome:
        return Outcome(scores=(0 if self.out else self.total,), reason="rolled")

    @override
    def state(self) -> dict[str, object]:
        return {"die": hidden(self.die, [0]), "total": self.total, "time": self.time}


class Draft(Environment[NoConfig]):
    """All pick a card at the same time, then pass their hands on. Picks stay secret to the end."""

    properties: ClassVar[Properties] = Properties(
        name="draft", rules_version=1, min_players=2, max_players=4
    )

    @override
    def setup(self) -> None:
        deck = list(range(40))
        self.rng.stream("deck").shuffle(deck)
        self.hands = [sorted(deck[seat * 5 : seat * 5 + 5]) for seat in range(self.players)]
        self.box = deck[self.players * 5 :]
        self.picks: list[list[int]] = [[] for _ in range(self.players)]
        self.out: set[int] = set()
        self.round = 0

    @override
    def to_act(self) -> dict[int, str]:
        return {seat: "pick" for seat in range(self.players) if seat not in self.out}

    @override
    def observe(self, seat: int) -> dict[str, object]:
        return {"hand": self.hands[seat], "picks": self.picks[seat], "round": self.round}

    @override
    def legal(self, seat: int) -> list[LegalAction]:
        return [allow("pick", card=one_of(self.hands[seat]))]

    @override
    def apply(self, turn: Turn) -> None:
        self.out |= turn.forfeits
        for seat, hand in enumerate(self.hands):
            if seat in turn.actions:
                card = turn.actions[seat]["card"]
                self.picks[seat].append(card)
                hand.remove(card)
            else:
                _ = hand.pop(0)
        self.emit("picked", {"left": sorted(turn.forfeits)})
        self.hands = self.hands[1:] + self.hands[:1]
        self.round += 1
        if self.is_over():
            self.emit("shown", {"picks": self.picks, "hands": self.hands, "box": self.box})

    @override
    def is_over(self) -> bool:
        return self.round >= 4 or len(self.out) == self.players

    @override
    def outcome(self) -> Outcome:
        return Outcome(scores=tuple(sum(cards) for cards in self.picks), reason="drafted")

    @override
    def state(self) -> dict[str, object]:
        def show(cards: list[list[int]]) -> object:
            if self.is_over():
                return cards
            return [
                hidden(some, [] if seat in self.out else [seat]) for seat, some in enumerate(cards)
            ]

        return {
            "hands": show(self.hands),
            "picks": show(self.picks),
            "box": self.box if self.is_over() else hidden(self.box, []),
            "round": self.round,
            "out": sorted(self.out),
        }


class DrawDiscard(Environment[NoConfig]):
    """The same player acts twice in a row: draws a card, then discards one."""

    properties: ClassVar[Properties] = Properties(
        name="draw_discard", rules_version=1, min_players=2, max_players=3
    )

    @override
    def setup(self) -> None:
        cards = list(range(1, 31))
        self.rng.stream("deck").shuffle(cards)
        self.hands = [sorted(cards[seat * 3 : seat * 3 + 3]) for seat in range(self.players)]
        self.deck = cards[self.players * 3 :]
        self.pile = [self.deck.pop()]
        self.turn = 0
        self.phase = "draw"
        self.turns = 0
        self.out: set[int] = set()

    @override
    def to_act(self) -> dict[int, str]:
        return {self.turn: self.phase}

    @override
    def observe(self, seat: int) -> dict[str, object]:
        return {
            "hand": self.hands[seat],
            "pile": self.pile,
            "turns": self.turns,
            "out": sorted(self.out),
        }

    @override
    def legal(self, seat: int) -> list[LegalAction]:
        if self.phase == "discard":
            return [allow("discard", card=one_of(self.hands[seat]))]
        return [allow("deck"), allow("pile")] if self.pile else [allow("deck")]

    @override
    def apply(self, turn: Turn) -> None:
        seat = self.turn
        if turn.forfeits:
            self.out.add(seat)
            self.emit("left", {"player": seat})
            self.next_turn()
        elif self.phase == "discard":
            card = turn.actions[seat]["card"]
            self.hands[seat].remove(card)
            self.pile.append(card)
            self.emit("discarded", {"player": seat, "card": card})
            self.next_turn()
        else:
            if turn.actions[seat]["kind"] == "deck":
                card = self.deck.pop()
                self.emit("drew", {"player": seat, "card": hidden(card, [seat])})
            else:
                card = self.pile.pop()
                self.emit("took", {"player": seat, "card": card})
            self.hands[seat] = sorted([*self.hands[seat], card])
            self.phase = "discard"
        if self.is_over():
            self.emit("showdown", {"hands": self.hands})

    def next_turn(self) -> None:
        self.phase = "draw"
        self.turns += 1
        for _ in range(self.players):
            self.turn = (self.turn + 1) % self.players
            if self.turn not in self.out:
                return

    @override
    def is_over(self) -> bool:
        return self.turns >= 10 or len(self.out) >= self.players - 1

    @override
    def outcome(self) -> Outcome:
        scores = [-1 if seat in self.out else sum(hand) for seat, hand in enumerate(self.hands)]
        return Outcome(scores=tuple(scores), reason="showdown")

    @override
    def state(self) -> dict[str, object]:
        hands: object = self.hands
        if not self.is_over():
            hands = [hidden(hand, [seat]) for seat, hand in enumerate(self.hands)]
        return {
            "hands": hands,
            "deck": hidden(self.deck, []),
            "pile": self.pile,
            "turn": self.turn,
            "phase": self.phase,
            "turns": self.turns,
            "out": sorted(self.out),
        }


class LastStanding(Environment[NoConfig]):
    """All guess the sum of the hidden dice at the same time. The worst guess costs a life."""

    properties: ClassVar[Properties] = Properties(
        name="last_standing", rules_version=1, min_players=3, max_players=5
    )

    @override
    def setup(self) -> None:
        self.lives = [2] * self.players
        self.round = 0
        self.last: dict[str, object] | None = None
        self.deal()

    def alive(self) -> list[int]:
        return [seat for seat, lives in enumerate(self.lives) if lives > 0]

    def deal(self) -> None:
        stream = self.rng.stream("dice")
        self.dice = {seat: stream.randint(1, 6) for seat in self.alive()}

    @override
    def to_act(self) -> dict[int, str]:
        return dict.fromkeys(self.alive(), "guess")

    @override
    def observe(self, seat: int) -> dict[str, object]:
        return {
            "die": self.dice[seat],
            "lives": self.lives,
            "round": self.round,
            "last": self.last,
        }

    @override
    def legal(self, seat: int) -> list[LegalAction]:
        return [allow("guess", total=integer(len(self.dice), 6 * len(self.dice)))]

    @override
    def apply(self, turn: Turn) -> None:
        for seat in turn.forfeits:
            self.lives[seat] = 0
        total = sum(self.dice.values())
        off = {seat: abs(action["total"] - total) for seat, action in turn.actions.items()}
        for seat, distance in off.items():
            self.lives[seat] -= distance == max(off.values())
        self.last = {"dice": sorted(self.dice.items()), "off": sorted(off.items())}
        self.emit("revealed", self.last | {"lives": self.lives})
        self.round += 1
        if self.is_over():
            self.dice = {}
        else:
            self.deal()

    @override
    def is_over(self) -> bool:
        return len(self.alive()) <= 1 or self.round >= 30

    @override
    def outcome(self) -> Outcome:
        return Outcome(scores=tuple(self.lives), reason="last_standing")

    @override
    def state(self) -> dict[str, object]:
        dice = [
            hidden(self.dice[seat], [seat]) if seat in self.dice else None
            for seat in range(self.players)
        ]
        return {"dice": dice, "lives": self.lives, "round": self.round, "last": self.last}


class SecretBids(Environment[NoConfig]):
    """Three players bid one after another. The bids, which are the only secrets, are shown last."""

    properties: ClassVar[Properties] = Properties(
        name="secret_bids", rules_version=1, min_players=3, max_players=3
    )

    @override
    def setup(self) -> None:
        self.bids: list[int] = []
        self.prize = self.rng.stream("prize").randint(1, 9)

    @override
    def to_act(self) -> dict[int, str]:
        return {len(self.bids): "bid"}

    @override
    def observe(self, seat: int) -> dict[str, object]:
        return {"prize": self.prize}

    @override
    def legal(self, seat: int) -> list[LegalAction]:
        return [allow("bid", amount=integer(0, 9))]

    @override
    def apply(self, turn: Turn) -> None:
        # Each player is asked once, so one who has left is not asked again.
        self.bids.append(0 if turn.forfeits else turn.actions[len(self.bids)]["amount"])
        self.emit("bid_made", {})
        if self.is_over():
            self.emit("shown", {"bids": self.bids})

    @override
    def is_over(self) -> bool:
        return len(self.bids) == 3

    @override
    def outcome(self) -> Outcome:
        bids = [*self.bids, 0, 0, 0][:3]
        scores = [self.prize - bid if bid == max(bids) else 0 for bid in bids]
        return Outcome(scores=tuple(scores), reason="shown")

    @override
    def state(self) -> dict[str, object]:
        bids: object = self.bids
        if not self.is_over():
            bids = [hidden(bid, [seat]) for seat, bid in enumerate(self.bids)]
        return {"prize": self.prize, "bids": bids}


class Trades(Environment[NoConfig]):
    """A free rule, whose default is to order nothing."""

    properties: ClassVar[Properties] = Properties(
        name="trades", rules_version=1, min_players=1, max_players=1
    )
    prices: ClassVar[dict[str, int]] = {"rope": 3, "salt": 4}

    @override
    def setup(self) -> None:
        self.time = 0
        self.out = False
        self.money = 0

    @override
    def to_act(self) -> dict[int, str]:
        return {0: "trade"}

    @override
    def observe(self, seat: int) -> dict[str, object]:
        return {"money": self.money, "prices": self.prices}

    @override
    def legal(self, seat: int) -> list[LegalAction]:
        return [allow_any("orders")]

    @override
    def default_action(self, seat: int) -> dict[str, object] | None:
        return {"kind": "orders", "orders": []}

    @override
    def refuse(self, seat: int, action: Action) -> str | None:
        if action.keys() != {"kind", "orders"} or not isinstance(action["orders"], list):
            return "send a list called orders"
        for order in action["orders"]:
            if not isinstance(order, dict) or order.keys() != {"good", "count"}:
                return "an order needs a good and a count"
            if order["good"] not in ("rope", "salt"):
                return "the good must be rope or salt"
            if not self.is_count(order["count"]):
                return "the count must be a whole number from 1 to 9"
        return None

    def is_count(self, count: object) -> bool:
        return type(count) is int and 1 <= count <= 9

    @override
    def apply(self, turn: Turn) -> None:
        self.time += 1
        self.out = bool(turn.forfeits)
        for action in turn.actions.values():
            for order in action["orders"]:
                self.money += self.price(order["good"]) * order["count"]

    def price(self, good: str) -> int:
        return self.prices[good]

    @override
    def is_over(self) -> bool:
        return self.time >= 6 or self.out

    @override
    def outcome(self) -> Outcome:
        return Outcome(scores=(self.money,), reason="closed")

    @override
    def state(self) -> dict[str, object]:
        return {"money": self.money, "time": self.time}


class HighLow(Environment[NoConfig]):
    """One player guesses the next card. The state keeps the card that was turned over last."""

    properties: ClassVar[Properties] = Properties(
        name="high_low", rules_version=1, min_players=1, max_players=1
    )

    @override
    def setup(self) -> None:
        self.deck = list(range(20))
        self.rng.stream("deck").shuffle(self.deck)
        self.card = self.deck.pop()
        self.points = 0
        self.out = False

    @override
    def to_act(self) -> dict[int, str]:
        return {0: "guess"}

    @override
    def observe(self, seat: int) -> dict[str, object]:
        return {"card": self.card}

    @override
    def legal(self, seat: int) -> list[LegalAction]:
        return [allow("higher"), allow("lower")]

    @override
    def apply(self, turn: Turn) -> None:
        self.out = bool(turn.forfeits)
        for action in turn.actions.values():
            old, self.card = self.card, self.deck.pop()
            self.points += (self.card > old) == (action["kind"] == "higher")
            self.emit("turned", {"card": self.card})

    @override
    def is_over(self) -> bool:
        return self.out or len(self.deck) <= 12

    @override
    def outcome(self) -> Outcome:
        return Outcome(scores=(self.points,), reason="finished")

    @override
    def state(self) -> dict[str, object]:
        # Nobody tells the player their points, except by the score at the end.
        points = self.points if self.is_over() else hidden(self.points, [])
        return {"deck": hidden(self.deck, []), "card": self.card, "points": points}


class Memo(Trades):
    """Takes any JSON at all, however deep."""

    @override
    def refuse(self, seat: int, action: Action) -> str | None:
        return None if action.keys() == {"kind", "orders"} else "send only orders"

    @override
    def apply(self, turn: Turn) -> None:
        self.time += 1
        self.out = bool(turn.forfeits)


class SecretOrders(Environment[NoConfig]):
    """Two players write a secret order, one after the other. The rule for it is free."""

    properties: ClassVar[Properties] = Properties(
        name="secret_orders", rules_version=1, min_players=2, max_players=2
    )

    @override
    def setup(self) -> None:
        self.orders: list[object] = []

    @override
    def to_act(self) -> dict[int, str]:
        return {len(self.orders) % 2: "order"}

    @override
    def observe(self, seat: int) -> dict[str, object]:
        return {"mine": self.orders[seat::2], "count": len(self.orders)}

    @override
    def legal(self, seat: int) -> list[LegalAction]:
        return [allow_any("order")]

    @override
    def default_action(self, seat: int) -> dict[str, object] | None:
        return {"kind": "order", "count": 0}

    @override
    def refuse(self, seat: int, action: Action) -> str | None:
        count = action.get("count")
        good = action.keys() == {"kind", "count"} and type(count) is int and 0 <= count <= 99
        return None if good else "send a count from 0 to 99"

    @override
    def apply(self, turn: Turn) -> None:
        seat = len(self.orders) % 2
        self.orders.append(turn.actions[seat]["count"] if seat in turn.actions else None)
        if turn.forfeits:
            self.orders = [None] * 4
        self.emit("written", {})
        if self.is_over():
            self.emit("shown", {"orders": self.orders})

    @override
    def is_over(self) -> bool:
        return len(self.orders) >= 4

    @override
    def outcome(self) -> Outcome:
        return Outcome(scores=(0, 0), reason="written")

    @override
    def state(self) -> dict[str, object]:
        if self.is_over():
            return {"orders": self.orders}
        return {"orders": [hidden(order, [i % 2]) for i, order in enumerate(self.orders)]}


TRADE = {"kind": "orders", "orders": [{"good": "rope", "count": 1}]}
"""An example for `Trades`, because the checker cannot guess the names of the fields."""

MORE_CORRECT: tuple[GameClass, ...] = (
    Tally,
    Duel,
    Roles,
    Solo,
    Draft,
    DrawDiscard,
    LastStanding,
    SecretBids,
    Trades,
    HighLow,
    Memo,
    SecretOrders,
)


# Mistakes that show after a bot has failed.


class LateForfeit(Tally):
    """The second half of the match does not expect a player to fail."""

    length = 30

    @override
    def apply(self, turn: Turn) -> None:
        if self.time >= 15:
            _ = turn.actions[self.turn]
        super().apply(turn)


class AskedAgainLater(Tally):
    """Asks a player who has left again, but only some steps later."""

    length = 30

    @override
    def setup(self) -> None:
        super().setup()
        self.left_at: dict[int, int] = {}

    @override
    def next_turn(self) -> None:
        for seat in self.out:
            _ = self.left_at.setdefault(seat, self.time)
        for _ in range(self.players):
            self.turn = (self.turn + 1) % self.players
            if self.turn not in self.out or self.time - self.left_at[self.turn] >= 12:
                return


class EndlessAfterForfeit(Tally):
    """The clock stops when somebody has left."""

    @override
    def apply(self, turn: Turn) -> None:
        if self.out:
            self.time -= 1
        super().apply(turn)


class CardsOfThoseWhoLeft(Tally):
    """Shows the cards of a player who has left, although the state still hides them."""

    @override
    def observe(self, seat: int) -> dict[str, object]:
        return super().observe(seat) | {"left": [self.cards[left] for left in sorted(self.out)]}


class FaultShowsCard(Tally):
    """The event about a fault holds the player's card."""

    properties: ClassVar[Properties] = Properties(
        name="fault_shows_card",
        rules_version=1,
        min_players=3,
        max_players=4,
        max_steps=100,
        handles_faults=True,
    )

    @override
    def apply(self, turn: Turn) -> None:
        for seat in turn.faults:
            self.emit("fault", {"player": seat, "card": self.cards[seat]})
        super().apply(turn)


class CountsLooksAfterForfeit(Tally):
    """Gives a point for each look, once somebody has left."""

    @override
    def observe(self, seat: int) -> dict[str, object]:
        self.points[seat] += bool(self.out)
        return super().observe(seat)


# Mistakes with secrets.


class SeesEarlierBids(SecretBids):
    """A player sees the bids of those before them. No random draw changes these."""

    @override
    def observe(self, seat: int) -> dict[str, object]:
        return super().observe(seat) | {"bids": self.bids}


class BidsNotMarked(SecretBids):
    """The state shows the bids to everybody."""

    @override
    def state(self) -> dict[str, object]:
        return super().state() | {"bids": self.bids, "box": hidden(0, [])}


class LuckyDeck(Tally):
    """Tells all whether the last card of the deck is a multiple of 7, which few changes show."""

    @override
    def observe(self, seat: int) -> dict[str, object]:
        return super().observe(seat) | {"lucky": self.deck[-1] % 7 == 0}


class HighestBegins(Tally):
    """The player with the highest card begins, and the state does not say whose turn it is."""

    @override
    def setup(self) -> None:
        super().setup()
        self.turn = self.cards.index(max(self.cards))

    @override
    def state(self) -> dict[str, object]:
        return {name: value for name, value in super().state().items() if name != "turn"}


class CardsInDetail(Tally):
    """The details of the result, which are published, hold cards that the state still hides."""

    @override
    def outcome(self) -> Outcome:
        return super().outcome().model_copy(update={"detail": {"deck": [*self.deck]}})

    @override
    def show(self) -> None:
        self.emit("finished", {})

    @override
    def state(self) -> dict[str, object]:
        cards = [hidden(card, [seat]) for seat, card in enumerate(self.cards)]
        return super().state() | {"cards": cards, "deck": hidden(self.deck, [])}


class SeesEarlierOrders(SecretOrders):
    """A player sees the orders of the other one, which a free rule allowed."""

    @override
    def observe(self, seat: int) -> dict[str, object]:
        return super().observe(seat) | {"all": self.orders}


class ReasonTells(CardsInDetail):
    """The reason of the result says who had the highest card, which stays hidden."""

    @override
    def outcome(self) -> Outcome:
        best = self.cards.index(max(self.cards))
        update = {"reason": f"best_card_{best}", "detail": {}}
        return super().outcome().model_copy(update=update)


# Other mistakes.


class DefaultFails(Tally):
    """The default action is legal, but the game cannot carry it out."""

    @override
    def legal(self, seat: int) -> list[LegalAction]:
        return [allow("add", points=integer(0, 1000))]

    @override
    def default_action(self, seat: int) -> dict[str, object] | None:
        return {"kind": "add", "points": 377}

    @override
    def apply(self, turn: Turn) -> None:
        if any(action["points"] == 377 for action in turn.actions.values()):
            message = "there is no such number"
            raise ValueError(message)
        super().apply(turn)


class ExitsInOutcome(Tally):
    """Ends the whole program when it is asked for a result too early."""

    @override
    def outcome(self) -> Outcome:
        if not self.is_over():
            message = "no result yet"
            raise SystemExit(message)
        return super().outcome()


class ExitsInRefuse(Trades):
    """Ends the whole program when it gets a strange action."""

    @override
    def refuse(self, seat: int, action: Action) -> str | None:
        if not isinstance(action.get("orders"), list):
            message = "bad orders"
            raise SystemExit(message)
        return super().refuse(seat, action)


class TextAsCount(Trades):
    """Compares the count with a number before it knows that it is one."""

    @override
    def is_count(self, count: object) -> bool:
        return 1 <= count <= 9  # pyright: ignore[reportOperatorIssue]  # reason: this mistake is what the checker must find


class NoPriceForRope(Trades):
    """Allows an order that it cannot carry out."""

    @override
    def price(self, good: str) -> int:
        return {"salt": 4}[good]


MORE_BROKEN: dict[str, tuple[GameClass, ...]] = {
    "answers": (DefaultFails, NoPriceForRope),
    "score": (ExitsInOutcome,),
    "questions": (CountsLooksAfterForfeit,),
    "refuse": (ExitsInRefuse, TextAsCount),
    "forfeits": (LateForfeit, AskedAgainLater, EndlessAfterForfeit),
    "secrets": (
        CardsOfThoseWhoLeft,
        FaultShowsCard,
        SeesEarlierBids,
        LuckyDeck,
        HighestBegins,
        CardsInDetail,
        SeesEarlierOrders,
        ReasonTells,
    ),
    "markers": (BidsNotMarked,),
}
"""The broken games, by the code of the check that must catch them."""

MORE_ALSO: dict[GameClass, set[str]] = {
    # The game fails, whichever check tries the action first.
    DefaultFails: {"legal", "forfeits"},
    NoPriceForRope: {"refuse", "forfeits"},
    # Every kind of match asks for the result.
    ExitsInOutcome: {"forfeits"},
}
"""Other codes that are acceptable for the same mistake, besides its own."""
