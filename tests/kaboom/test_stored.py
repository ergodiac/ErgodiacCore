"""Stored matches, played again: they show a change to the rules that nobody meant.

If a test fails here because the rules changed on purpose, raise `rules_version` in the game and in
`specs/games/kaboom.md`, and run `python tests/kaboom/test_stored.py` to write new matches.
"""

import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

from players import play

from ergodiac.core.env import Turn
from ergodiac.core.local import new_game
from ergodiac.games.kaboom import Kaboom, KaboomConfig

FILE = Path(__file__).with_name("stored.json")
MATCHES = {
    184: {"dealt": 2, "hand_size": 4, "turns_before_call": 1},
    110: {"dealt": 3, "hand_size": 6, "turn_cap": 6, "fault_limit": 3},
}


def test_the_stored_matches_still_play_the_same():
    stored = json.loads(FILE.read_text(encoding="utf-8"))
    assert stored["rules_version"] == Kaboom.properties.rules_version
    phases: Counter[str] = Counter()
    for match in stored["matches"]:
        config = KaboomConfig(**match["config"])
        game = new_game(Kaboom, config, players=match["players"], seed=match["seed"])
        for actions, faults in match["turns"]:
            phases.update(game.to_act().values())
            game.apply(
                Turn(
                    actions={int(seat): action for seat, action in actions.items()},
                    faults={int(seat): fault for seat, fault in faults.items()},
                )
            )
        assert ending(game) == match["ending"]
    assert len(phases) == 12


def ending(game: Kaboom) -> dict[str, Any]:
    """Return the result, and a hash of all that every player can see at the end."""
    outcome = game.outcome()
    seen = [game.observe(seat) for seat in range(game.players)]
    text = json.dumps(seen, sort_keys=True)
    return {
        "scores": list(outcome.scores),
        "ranks": list(outcome.ranks or ()),
        "reason": outcome.reason,
        "seen": hashlib.sha256(text.encode()).hexdigest(),
    }


def write() -> None:
    matches: list[Any] = []
    for seed, settings in MATCHES.items():
        turns: list[Any] = []
        config = settings | {"log": 800}
        steps = play(seed, players=4, wild=0.01, faults=0.02, settings=config, turns=turns)
        *_, game = steps
        matches.append(
            {"seed": seed, "players": 4, "config": config, "turns": turns, "ending": ending(game)}
        )
    stored = {"rules_version": Kaboom.properties.rules_version, "matches": matches}
    _ = FILE.write_text(json.dumps(stored, separators=(",", ":")) + "\n", encoding="utf-8")


if __name__ == "__main__":
    write()
