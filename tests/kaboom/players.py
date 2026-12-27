"""Players for whole matches: one that plays at random, and one that plays with some sense."""

from collections.abc import Callable, Iterator
from random import Random
from typing import Any

from ergodiac.core.env import Turn
from ergodiac.core.local import new_game
from ergodiac.games.kaboom import Kaboom, KaboomConfig
from ergodiac.games.kaboom.cards import rank, value
from ergodiac.sdk import Request

type Seen = dict[str, Any]
type Mover = Callable[[Request], dict[str, Any]]

UNKNOWN = 6.5  # About what an unknown card is worth.


def sensible(request: Request) -> dict[str, Any]:  # noqa: PLR0911  # reason: one for each phase
    """Get rid of high cards and pair what is known. Where nothing matters, play at random."""
    seen, me = request.observation, request.observation["me"]
    known = {(card["seat"], card["pos"]): card["card"] for card in seen["known"]}
    worth = {
        pos: value(known[me, pos]) if (me, pos) in known else UNKNOWN
        for pos in seen["players"][me]["held"]
    }
    by_worth = sorted(worth, key=lambda pos: -worth[pos])
    match request.phase:
        case "turn" if worth and worth[by_worth[0]] > value(seen["now"]["drawn"]):
            return {"kind": "swap", "pos": by_worth[0]}
        case "turn":
            return {"kind": "place"}
        case "pair":
            target = rank(seen["pile"][-1])
            queue = [
                {"seat": s, "pos": p} for (s, p), card in known.items() if rank(card) == target
            ]
            return {"kind": "pair", "queue": sorted(queue, key=lambda place: place["seat"] != me)}
        case "give":
            return {"kind": "give", "positions": by_worth[: len(seen["now"]["owed"])]}
        case "shuffle":
            return {"kind": "keep"}
        case "call":
            return {"kind": "call" if sum(worth.values()) < 2 * UNKNOWN else "end_turn"}
        case _:
            return request.random_action()


def play(
    seed: int,
    *,
    players: int = 4,
    wild: float = 0.1,
    faults: float = 0.0,
    forfeits: float = 0.0,
    settings: dict[str, Any] | None = None,
    turns: list[Any] | None = None,
) -> Iterator[Kaboom]:
    """Play a whole match, and return the game after every step.

    Args:
        seed: For the cards and the players.
        players: How many.
        wild: How often a player moves at random.
        faults: How often a bot fails.
        forfeits: How often a bot is taken out of the match.
        settings: The settings of the match.
        turns: A list to which the actions and faults of every step are added.
    """
    rng = Random(seed)  # noqa: S311  # reason: it plays a game
    game = new_game(Kaboom, KaboomConfig(**(settings or {})), players=players, seed=seed)
    yield game
    while asked := game.to_act():
        actions: dict[int, Any] = {}
        failed: dict[int, str] = {}
        out: set[int] = set()
        for seat, phase in asked.items():
            if rng.random() < forfeits:
                out.add(seat)
            elif rng.random() < faults:
                failed[seat] = "timeout"
            else:
                legal = [rule.model_dump(exclude_none=True) for rule in game.legal(seat)]
                request = Request(observation=game.observe(seat), legal=legal, phase=phase, rng=rng)
                wildly = rng.random() < wild
                actions[seat] = request.random_action() if wildly else sensible(request)
        if turns is not None:
            turns.append([actions, failed])
        game.apply(Turn(actions=actions, faults=failed, forfeits=frozenset(out)))
        yield game
    assert game.is_over()
