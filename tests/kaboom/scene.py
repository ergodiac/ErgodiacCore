"""Set up a position by hand, and play on from it."""

from typing import Any

from ergodiac.core.env import Turn
from ergodiac.core.legal import violation
from ergodiac.core.local import new_game
from ergodiac.games.kaboom import Kaboom, KaboomConfig

FAULT = None
OUT = "out"
"""Instead of an answer: the bot is taken out of the match."""

QUIET: dict[str, dict[str, Any]] = {
    "turn": {"kind": "place"},
    "pair": {"kind": "pair", "queue": []},
    "jack": {"kind": "skip"},
    "queen": {"kind": "skip"},
    "queen_swap": {"kind": "skip"},
    "shuffle": {"kind": "keep"},
    "call": {"kind": "end_turn"},
}


def pairs(*places: tuple[int, int]) -> dict[str, Any]:
    return {"kind": "pair", "queue": [{"seat": seat, "pos": pos} for seat, pos in places]}


def look(seat: int, pos: int) -> dict[str, Any]:
    return {"kind": "look", "at": {"seat": seat, "pos": pos}}


class Scene:
    """A match from a given position. The seat after the dealer, seat 0, has the first turn.

    A hand is written as `"Ks 3h - 7d"`, and `-` is an empty position. The deck is written in the
    order in which it is drawn. Everybody has looked at position 0, or at `looks`, where `-` is a
    fault and `out` a forfeit.
    """

    def __init__(
        self,
        *hands: str,
        deck: str = "",
        pile: str = "",
        looks: str = "",
        seed: int = 0,
        **settings: Any,
    ) -> None:
        rows = [hand.split() for hand in hands]
        shape = {"dealt": 1, "hand_size": len(rows[0]), "dealer": len(rows) - 1}
        self.game = new_game(
            Kaboom, KaboomConfig(**(shape | settings)), players=len(rows), seed=seed
        )
        self.match = self.game.match
        self.table = self.match.table
        self.table.hands[:] = [[None if card == "-" else card for card in row] for row in rows]
        self.table.deck[:] = deck.split()[::-1]
        self.table.pile[:] = pile.split()
        self.events: list[dict[str, Any]] = []
        self.told: list[list[dict[str, Any]]] = [[] for _ in rows]
        first: dict[int, Any] = dict(enumerate(looks.split() or ["0"] * len(rows)))
        answers = {"-": FAULT, OUT: OUT}
        self._apply(
            {
                seat: answers[pos] if pos in answers else {"kind": "look", "pos": int(pos)}
                for seat, pos in first.items()
            }
        )

    def _apply(self, answers: dict[int, Any]) -> None:
        actions = {seat: answer for seat, answer in answers.items() if isinstance(answer, dict)}
        for seat, action in actions.items():
            assert self.allows(seat, action), f"seat {seat} may not {action}"
        faults = {seat: "timeout" for seat, answer in answers.items() if answer is FAULT}
        forfeits = frozenset(seat for seat, answer in answers.items() if answer == OUT)
        self.game.apply(Turn(actions=actions, faults=faults, forfeits=forfeits))
        for to, event in self.match.journal.step:
            (self.events if to is None else self.told[to]).append(event)

    def allows(self, seat: int, action: dict[str, Any]) -> bool:
        return violation(action, self.game.legal(seat)) is None

    def _quiet(self, seat: int, phase: str) -> dict[str, Any]:
        """Do as little as possible."""
        if phase in QUIET:
            return QUIET[phase]
        if phase == "give":
            count = min(len(self.sees(seat)["now"]["owed"]), len(self.table.held(seat)))
            return {"kind": "give", "positions": self.table.held(seat)[:count]}
        action = self.game.default_action(seat)
        assert action is not None
        return dict(action)

    def go(self, phase: str, answers: dict[int, Any] | None = None) -> None:
        """Play on quietly until this phase, and then give these answers to it."""
        for _ in range(1000):
            asked = self.game.to_act()
            assert asked, f"play ended before {phase}"
            there = phase in asked.values()
            if there and answers is None:
                return
            quiet = {seat: self._quiet(seat, what) for seat, what in asked.items()}
            if there:
                assert set(answers or {}) <= set(asked), f"asked: {asked}"
            self._apply(quiet | (answers or {}) if there else quiet)
            if there:
                return
        raise AssertionError(f"{phase} never came")

    def end_turn(self) -> None:
        """Play on quietly until the next turn, or to the end."""
        turns = sum(self.match.turns)
        while not self.game.is_over() and sum(self.match.turns) == turns:
            asked = self.game.to_act()
            self._apply({seat: self._quiet(seat, phase) for seat, phase in asked.items()})

    def sees(self, seat: int) -> dict[str, Any]:
        """Return what this player is sent now."""
        return self.game.observe(seat)

    def hand(self, seat: int) -> str:
        return " ".join(card or "-" for card in self.table.hands[seat])

    def heard(self, kind: str) -> list[dict[str, Any]]:
        """Return the public events of this kind, without their kind and time."""
        return [
            {name: field for name, field in event.items() if name not in {"at", "kind"}}
            for event in self.events
            if event["kind"] == kind
        ]

    def knows(self, seat: int) -> dict[tuple[int, int], str]:
        return {place: known.card for place, known in self.table.known[seat].items()}
