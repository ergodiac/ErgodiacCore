"""Games that random moves end at once, so that their later turns need a sensible player.

`Ridge` is correct. The others have one mistake each, which shows only from turn 20 on.

Every class is at module level, so that a new Python process can import it.
"""

from collections.abc import Mapping

from ergodiac.core.boundary import Request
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
)

LATE = 20


class Ridge(Environment[NoConfig]):
    """Two climbers share a rope for 25 turns, and each has a hidden card.

    Every turn both choose a path at once. Only one of 1000 is safe, and any other ends the match.
    From turn 20 on they also make a camp each turn.
    """

    properties = Properties(name="ridge", rules_version=1, min_players=2, max_players=2)

    def setup(self) -> None:
        deck = list(range(10))
        self.rng.stream("deck").shuffle(deck)
        self.cards = deck[:2]
        self.turn = 0
        self.camping = False
        self.fallen = False
        self.tents = 0
        self.find_path()

    def find_path(self) -> None:
        # Not the first or the last, which the checker likes to choose.
        self.safe = self.rng.stream("path").randint(1, 998)

    def to_act(self) -> Mapping[int, str]:
        return dict.fromkeys((0, 1), "camp" if self.camping else "climb")

    def observe(self, seat: int) -> dict[str, object]:
        return {"turn": self.turn, "safe": self.safe, "card": self.cards[seat]}

    def legal(self, seat: int) -> list[LegalAction]:
        if self.camping:
            return [allow("camp", tents=integer(1, 3))]
        return [allow("climb", path=integer(0, 999))]

    def apply(self, turn: Turn) -> None:
        if turn.forfeits:
            self.fallen = True
        elif self.camping:
            self.tents += sum(action["tents"] for action in turn.actions.values())
            self.camping = False
            self.turn += 1
        elif any(action["path"] != self.safe for action in turn.actions.values()):
            self.fallen = True
        else:
            self.camping = self.turn >= LATE
            self.turn += not self.camping
            self.find_path()
        self.emit("moved", {"turn": self.turn, "safe": self.safe, "tents": self.tents})

    def is_over(self) -> bool:
        return self.fallen or self.turn == 25

    def outcome(self) -> Outcome:
        return Outcome(scores=(self.turn, self.turn), reason="fell" if self.fallen else "climbed")

    def state(self) -> dict[str, object]:
        return {
            "cards": [hidden(card, [seat]) for seat, card in enumerate(self.cards)],
            "turn": self.turn,
            "safe": self.safe,
            "tents": self.tents,
        }


class LateRule(Ridge):
    """The rules allow three tents, and `apply` fails on them."""

    def apply(self, turn: Turn) -> None:
        if any(action.get("tents") == 3 for action in turn.actions.values()):
            message = "there is no third tent"
            raise ValueError(message)
        super().apply(turn)


class LateLeak(Ridge):
    """In the camp, each player sees the other's hidden card."""

    def observe(self, seat: int) -> dict[str, object]:
        seen = super().observe(seat)
        return seen | {"rival": self.cards[1 - seat]} if self.camping else seen


class LateSlips(Ridge):
    """In the camp, the order of a set differs in each process, and `apply` fails on a forfeit."""

    def state(self) -> dict[str, object]:
        names = list({"red", "green", "blue", "white"}) if self.camping else []
        return super().state() | {"names": names}

    def apply(self, turn: Turn) -> None:
        if self.camping and turn.forfeits:
            message = "the tent is empty"
            raise ValueError(message)
        super().apply(turn)


class FreeCamp(Ridge):
    """The camp has a free rule. It is correct."""

    def legal(self, seat: int) -> list[LegalAction]:
        return [allow_any("camp")] if self.camping else super().legal(seat)

    def default_action(self, seat: int) -> dict[str, object] | None:
        return {"kind": "camp", "tents": 1} if self.camping else None

    def refuse(self, seat: int, action: Action) -> str | None:
        fine = action.keys() == {"kind", "tents"} and type(action["tents"]) is int
        return None if fine and 1 <= action["tents"] <= 3 else "bring 1 to 3 tents"


class CarelessCamp(FreeCamp):
    """Compares the number of tents before it checks the type."""

    def refuse(self, seat: int, action: Action) -> str | None:
        return None if 1 <= action.get("tents", 0) <= 3 else "bring 1 to 3 tents"


def climber(request: Request) -> dict[str, object]:
    """Take the safe path, and always bring two tents."""
    if request.phase == "camp":
        return {"kind": "camp", "tents": 2}
    return {"kind": "climb", "path": request.observation["safe"]}
