"""A simple bot for Kaboom, to play against and to start from.

It gets rid of its highest card when it can, pairs only cards that it knows, and calls Kaboom when
its hand looks low. The game remembers every card that the bot has seen, and sends it with each
request, so this bot remembers nothing itself. The rules are in `specs/games/kaboom.md`.
"""

from typing import Any

from ergodiac.sdk import Bot, Request, run

type Place = tuple[int, int]  # A seat and a position.
type Now = dict[str, Any]  # What the request is about, such as the card that was drawn.
type Move = dict[str, Any]

UNKNOWN = 6  # What a card is worth on average. The bot expects this of a card that it has not seen.
CALL_AT = 7  # Call with a hand that is worth this or less.


def rank(card: str) -> str:
    """Return what must be the same for a pair."""
    return card if card == "Jo" else card[:-1]


def value(card: str) -> int:
    """Return what the card adds to my score. Low is good."""
    if card == "Jo":
        return -1
    if rank(card) == "K":
        return 0 if card in ("Ks", "Kc") else 13
    return {"A": 1, "J": 11, "Q": 12}.get(rank(card)) or int(rank(card))


class KaboomBot(Bot):
    """Plays one match."""

    def act(self, request: Request) -> Move:
        self.see(request.observation)
        # `act_turn` for the phase `turn`, and so on.
        move: Move = getattr(self, f"act_{request.phase}")(request.observation["now"])
        return move

    def see(self, seen: dict[str, Any]) -> None:
        me = seen["me"]
        self.target = seen["pile"][-1] if seen["pile"] else ""
        self.known = {(card["seat"], card["pos"]): card["card"] for card in seen["known"]}
        everything = [
            (seat, pos)
            for seat, player in enumerate(seen["players"])
            for pos in player["held"]
            if not player["out"]
        ]
        # My cards, the worst one first. Then those of the others, the best one first.
        self.mine = sorted((p for p in everything if p[0] == me), key=self.guess, reverse=True)
        self.theirs = sorted((p for p in everything if p[0] != me), key=self.guess)

    def guess(self, place: Place) -> int:
        return value(self.known[place]) if place in self.known else UNKNOWN

    def look(self, places: list[Place]) -> Move:
        """Look at a card that I do not know yet, if there is one."""
        seat, pos = min(places, key=lambda place: place in self.known)
        return {"kind": "look", "at": {"seat": seat, "pos": pos}}

    def act_first_look(self, now: Now) -> Move:
        return {"kind": "look", "pos": 0}

    def act_turn(self, now: Now) -> Move:
        if self.mine and self.guess(self.mine[0]) > value(now["drawn"]):
            return {"kind": "swap", "pos": self.mine[0][1]}
        return {"kind": "place"}

    def act_pair(self, now: Now) -> Move:
        # My own cards first: they cost nothing. For a card of somebody else, I give a bad one.
        same = [
            place
            for place in self.mine + self.theirs
            if place in self.known and rank(self.known[place]) == rank(self.target)
        ]
        return {"kind": "pair", "queue": [{"seat": seat, "pos": pos} for seat, pos in same]}

    def act_give(self, now: Now) -> Move:
        return {"kind": "give", "positions": [pos for _, pos in self.mine[: len(now["owed"])]]}

    def act_six(self, now: Now) -> Move:
        return self.look(self.mine)

    def act_seven(self, now: Now) -> Move:
        return self.look(self.theirs)

    def act_jack(self, now: Now) -> Move:
        (_, mine), (seat, pos) = self.mine[0], self.theirs[0]
        if self.guess(self.mine[0]) > self.guess(self.theirs[0]):
            return {"kind": "swap", "pos": mine, "at": {"seat": seat, "pos": pos}}
        return {"kind": "skip"}

    def act_queen(self, now: Now) -> Move:
        return self.look(self.mine)

    def act_queen_second(self, now: Now) -> Move:
        return self.look(self.theirs)

    def act_queen_swap(self, now: Now) -> Move:
        mine, theirs = now["looked"]
        return {"kind": "swap" if value(mine["card"]) > value(theirs["card"]) else "skip"}

    def act_shuffle(self, now: Now) -> Move:
        return {"kind": "keep"}

    def act_call(self, now: Now) -> Move:
        low = sum(self.guess(place) for place in self.mine) <= CALL_AT
        return {"kind": "call" if low else "end_turn"}


if __name__ == "__main__":
    run(KaboomBot)
