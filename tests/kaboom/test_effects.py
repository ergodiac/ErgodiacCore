"""Section 5 of the rules: sixes, sevens, jacks and queens."""

from typing import Any

import pytest
from scene import FAULT, Scene, look, pairs

SKIP = {"kind": "skip"}
SWAP = {"kind": "swap"}


def test_a_six_shows_one_of_the_players_own_cards():
    scene = Scene("3h 4c", "Kd -", deck="6h 9c")

    scene.go("six", {0: look(0, 1)})

    assert scene.knows(0) == {(0, 0): "3h", (0, 1): "4c"}
    assert scene.heard("looked")[-1] == {"seat": 0, "place": {"seat": 0, "pos": 1}, "why": "six"}
    assert scene.told[0][-1]["card"] == "4c"
    assert len(scene.told[1]) == 1


def test_a_seven_shows_a_card_of_somebody_else():
    scene = Scene("4c -", "6h -", "Ks 9c", deck="7d 9d")

    scene.go("seven", {0: look(2, 1)})

    assert scene.knows(0) == {(0, 0): "4c", (2, 1): "9c"}
    assert scene.knows(2) == {(2, 0): "Ks"}


@pytest.mark.parametrize(("card", "seat"), [("6h", 0), ("7h", 1)])
def test_a_look_cannot_be_declined_or_go_to_the_wrong_hand(card: str, seat: int):
    scene = Scene("4c -", "5h -", deck=f"{card} 9d")
    scene.go("pair", {})

    assert scene.allows(0, look(seat, 0))
    assert not scene.allows(0, look(1 - seat, 0))
    assert not scene.allows(0, look(seat, 1))
    assert not scene.allows(0, SKIP)


def test_a_jack_swaps_two_cards_that_nobody_sees():
    scene = Scene("2d 3s", "Kh 4c", deck="Jc 9c")

    scene.go("jack", {0: {"kind": "swap", "pos": 1, "at": {"seat": 1, "pos": 0}}})

    assert scene.hand(0) == "2d Kh"
    assert scene.hand(1) == "3s 4c"
    # Seat 1 still knows its king, in its new place.
    assert scene.knows(1) == {(0, 1): "Kh"}
    assert scene.knows(0) == {(0, 0): "2d"}
    assert scene.heard("swapped") == [
        {"seat": 0, "pos": 1, "place": {"seat": 1, "pos": 0}, "why": "jack"}
    ]


def test_a_jack_can_be_declined():
    scene = Scene("2d 3s", "Kh 4c", deck="Jc 9c")

    scene.go("jack", {0: SKIP})

    assert scene.heard("no_effect") == [{"seat": 0, "why": "jack"}]
    assert scene.hand(0) == "2d 3s"


@pytest.mark.parametrize("own_first", [True, False])
@pytest.mark.parametrize("swap", [True, False])
def test_a_queen_shows_one_card_of_each_hand_and_may_swap_them(*, own_first: bool, swap: bool):
    scene = Scene("5d 3s", "9h 4c", "Kc 2s", deck="Qs 9c")
    order = [look(0, 1), look(1, 1)] if own_first else [look(1, 1), look(0, 1)]

    scene.go("queen")
    assert scene.sees(0)["now"] == {}
    scene.go("queen", {0: order[0]})
    assert [scene.allows(0, look(seat, 0)) for seat in range(3)] == [
        not own_first,
        own_first,
        own_first,
    ]
    assert not scene.allows(0, SKIP)
    scene.go("queen_second", {0: order[1]})
    assert (
        scene.sees(0)["now"]["looked"]
        == [
            {"seat": 0, "pos": 1, "card": "3s"},
            {"seat": 1, "pos": 1, "card": "4c"},
        ][:: 1 if own_first else -1]
    )
    scene.go("queen_swap", {0: SWAP if swap else SKIP})

    assert scene.hand(0) == ("5d 4c" if swap else "5d 3s")
    assert scene.hand(1) == ("9h 3s" if swap else "9h 4c")
    mine, theirs = ("4c", "3s") if swap else ("3s", "4c")
    assert scene.knows(0) == {(0, 0): "5d", (0, 1): mine, (1, 1): theirs}
    assert len(scene.heard("swapped")) == swap
    assert len(scene.heard("no_effect")) == (not swap)


def test_a_queen_can_be_declined_without_a_look():
    scene = Scene("5d 3s", "9h 4c", deck="Qs 9c")

    scene.go("queen", {0: SKIP})

    assert scene.game.to_act() == {0: "shuffle", 1: "shuffle"}
    assert scene.heard("no_effect") == [{"seat": 0, "why": "queen"}]


@pytest.mark.parametrize(
    ("card", "before", "phase"),
    [
        ("6c", {}, "six"),
        ("7c", {}, "seven"),
        ("Jc", {}, "jack"),
        ("Qc", {}, "queen"),
        ("Qc", {"queen": look(0, 0)}, "queen_second"),
        ("Qc", {"queen": look(0, 0), "queen_second": look(1, 0)}, "queen_swap"),
    ],
)
def test_the_rest_of_an_effect_is_lost_after_a_fault(card: str, before: dict[str, Any], phase: str):
    scene = Scene("5d 3s", "9h 4c", deck=f"{card} 9c")
    for step, answer in before.items():
        scene.go(step, {0: answer})

    scene.go(phase, {0: FAULT})

    assert scene.game.to_act() == {0: "shuffle", 1: "shuffle"}
    assert len(scene.heard("no_effect")) == 1
    assert scene.hand(0) == "5d 3s"
    # What was seen before the fault stays known.
    assert ((1, 0) in scene.knows(0)) == (phase == "queen_swap")


def test_a_player_who_goes_out_in_an_effect_only_has_that_event():
    scene = Scene("5d 3s", "9h 4c", deck="6c 9c", fault_limit=1)

    scene.go("six", {0: FAULT})

    assert scene.heard("out") == [{"seat": 0, "why": "faults"}]
    assert scene.heard("no_effect") == []


def test_effects_follow_all_rounds_in_the_order_of_the_cards():
    scene = Scene("3h 4c", "7s 5c", "7d 9c", deck="7h 9d 9s")

    scene.go("pair", {2: pairs((2, 0))})
    scene.go("pair", {1: pairs((1, 0))})
    scene.go("seven", {0: look(1, 1)})
    scene.go("seven", {2: look(0, 0)})
    scene.go("seven", {1: look(0, 0)})

    assert [event["seat"] for event in scene.heard("looked")[3:]] == [0, 2, 1]


def test_an_effect_belongs_to_whoever_placed_the_card_also_after_a_swap():
    scene = Scene("6h 4c", "5s 5c", deck="Kd 9d 9s")

    scene.go("turn", {0: {"kind": "swap", "pos": 0}})
    scene.go("six", {0: look(0, 1)})

    assert scene.knows(0) == {(0, 0): "Kd", (0, 1): "4c"}


def test_a_card_that_was_placed_by_a_pass_has_no_effect():
    scene = Scene("3h - -", "5s - -", deck="7h 9d 9s")

    scene.go("turn", {0: FAULT})
    scene.go("pair", {})

    assert scene.game.to_act() == {0: "shuffle", 1: "shuffle"}
    assert scene.heard("no_effect") == []
