"""Section 8.1 of the rules: one slow answer costs one penalty."""

from typing import Any

from scene import Scene

from ergodiac.core.env import Turn

HANDS = ("As - - -", "2s - - -", "3s - - -")
DECK = "9c 9d 9h 9s 10s 10c 10d 10h 5h 5d"
QUIET: dict[str, dict[str, Any]] = {
    "turn": {"kind": "place"},
    "pair": {"kind": "pair", "queue": []},
    "shuffle": {"kind": "keep"},
    "call": {"kind": "end_turn"},
}


def miss(scene: Scene, seat: int, *, busy: bool) -> None:
    """Let one player miss the request that is open now. The others play quietly."""
    asked = scene.game.to_act()
    assert seat in asked
    others = {other: QUIET[phase] for other, phase in asked.items() if other != seat}
    late = frozenset({seat} if busy else ())
    scene.game.apply(Turn(actions=others, faults={seat: "timeout"}, busy=late))


def held(scene: Scene, seat: int) -> int:
    return len(scene.table.held(seat))


def test_a_turn_that_is_missed_while_busy_is_a_pass_without_a_penalty():
    scene = Scene(*HANDS, deck=DECK)

    miss(scene, 0, busy=True)

    assert scene.table.pile == ["9c"]
    assert scene.match.turns == [1, 0, 0]
    assert held(scene, 0) == 1
    assert scene.sees(0)["faults"] == {"in_a_row": 1, "pairing": 0}


def test_rounds_that_are_missed_while_busy_do_not_count_towards_a_penalty():
    scene = Scene(*HANDS, deck=DECK, faults_per_card=2)

    for busy, cards, counted in [(False, 1, 1), (True, 1, 1), (True, 1, 1), (False, 2, 2)]:
        scene.go("pair")
        miss(scene, 1, busy=busy)
        assert held(scene, 1) == cards
        assert scene.match.pair_faults[1] == counted


def test_a_bot_that_is_always_busy_is_out_in_the_end():
    scene = Scene(*HANDS, deck=DECK, fault_limit=5)

    missed = 0
    while 1 not in scene.match.out:
        if 1 in scene.game.to_act():
            miss(scene, 1, busy=missed > 0)
            missed += 1
        else:
            scene.go(next(iter(scene.game.to_act().values())), {})

    assert missed == 5
    assert scene.match.pair_faults[1] == 1
