"""Sections 8 and 9 of the rules: faults, and players who are out."""

import pytest
from scene import FAULT, OUT, Scene, look, pairs


def out(scene: Scene) -> list[tuple[int, str]]:
    return [(event["seat"], event["why"]) for event in scene.heard("out")]


def dealt_out(scene: Scene) -> list[str]:
    return [event["card"] for event in scene.heard("placed") if event["why"] == "dealt_out"]


# Faults.


def test_a_pass_places_the_card_and_costs_a_penalty_at_once():
    scene = Scene("Ks 3h -", "9c - -", deck="7d 3s 9d", pile="2d")

    scene.go("turn", {0: FAULT})

    assert scene.table.pile == ["2d", "7d"]
    assert scene.hand(0) == "Ks 3h 3s"
    assert scene.heard("placed") == [{"seat": 0, "card": "7d", "why": "pass", "place": None}]
    assert scene.heard("penalty") == [{"seat": 0, "pos": 2, "why": "pass"}]
    assert scene.game.to_act() == {0: "pair", 1: "pair"}


def test_a_fault_in_the_other_phases_changes_nothing():
    scene = Scene("Ks 3h", "9c 4d", deck="10d 3s 9d", turns_before_call=0)

    scene.go("shuffle", {0: FAULT, 1: FAULT})
    scene.go("call", {0: FAULT})

    assert scene.match.caller is None
    assert scene.heard("shuffled") == []
    assert scene.heard("penalty") == []
    assert scene.match.in_a_row == [2, 1]


def test_whoever_does_not_look_at_first_knows_nothing():
    scene = Scene("Ks 3h", "9c 4d", deck="10d 3s 9d", looks="1 -")

    assert scene.knows(0) == {(0, 1): "3h"}
    assert scene.knows(1) == {}


def test_a_player_with_too_many_faults_in_a_row_is_out():
    deck = "9c 9d 9h 9s 10s 10c 10d 10h 5h 5d"
    scene = Scene("As - -", "2s - -", "Ks - -", deck=deck, fault_limit=3, faults_per_card=9)

    scene.go("pair", {2: FAULT})
    scene.go("pair", {2: pairs((2, 1))})  # A useless entry is still an answer.
    for faults in range(1, 4):
        assert out(scene) == []
        # The shuffle step, which comes between two rounds of pair-making, counts too.
        scene.go("pair" if faults % 2 else "shuffle", {2: FAULT})

    assert out(scene) == [(2, "faults")]


# Out in pair-making.


def test_a_full_hand_is_dealt_out_after_the_effects():
    scene = Scene("5d 2d - -", "7s 4h - -", "Kh 3c 7c 2s", "Qc 9d - -", deck="6h 4d 9c")

    scene.go("pair", {2: pairs((2, 0))})
    assert out(scene) == [(2, "hand_full")]
    assert set(scene.game.to_act()) == {0, 1, 3}
    scene.go("six", {0: look(0, 1)})
    assert dealt_out(scene) == ["Kh"]
    scene.go("pair", {})
    assert dealt_out(scene) == ["Kh", "3c"]
    scene.go("pair", {})
    scene.go("pair", {1: pairs((1, 0))})
    # The seven of seat 1 is used before the next card.
    scene.go("seven", {1: look(0, 0)})
    scene.go("pair", {})

    assert dealt_out(scene) == ["Kh", "3c", "7c", "2s"]
    assert scene.table.pile == ["6h", "Kh", "3c", "7c", "7s", "2s"]
    assert scene.hand(2) == "- - - -"
    assert scene.game.to_act() == dict.fromkeys((0, 1, 3), "shuffle")
    # The three that was dealt out has no effect, and neither has the seven.
    assert [event["seat"] for event in scene.heard("looked")[4:]] == [0, 1]
    scene.end_turn()
    scene.end_turn()
    assert scene.game.to_act() == {3: "turn"}


def test_no_effect_reaches_a_hand_that_waits():
    scene = Scene("5d 2d", "7s 4h", "Kh 3c", deck="7h 4d 9c")

    scene.go("pair", {2: pairs((2, 0))})
    scene.go("seven")

    assert scene.allows(0, look(1, 0))
    assert not scene.allows(0, look(2, 0))


def test_a_hand_that_waits_can_still_be_paired_and_gets_a_card_for_it():
    scene = Scene("5d 2d", "7s 9h", "Kh 9s", deck="9c 4d 9c")

    scene.go("pair", {2: pairs((2, 0))})
    scene.go("pair", {0: pairs((2, 1))})
    scene.go("give", {0: {"kind": "give", "positions": [1]}})
    scene.go("pair", {})

    assert dealt_out(scene) == ["Kh"]
    scene.go("pair", {})
    assert dealt_out(scene) == ["Kh", "2d"]


def test_the_effect_of_a_player_who_went_out_is_lost():
    scene = Scene("Kh 3c", "7s 4h", "8c -", deck="6h 4d 9c")

    scene.go("pair", {0: pairs((0, 0))})
    scene.go("pair", {})

    assert dealt_out(scene) == ["Kh"]
    assert scene.heard("no_effect") == []


def test_only_players_who_are_still_in_are_in_the_priority_order():
    scene = Scene("As 9s", "2s 5h", "3s 4s", deck="10c 10d 9h 9d", fault_limit=1)

    scene.go("shuffle", {1: FAULT})

    assert scene.sees(2)["now"] == {"round": 1, "priority": [2, 0]}


def test_a_player_who_goes_out_while_a_card_is_owed_still_gives_one():
    scene = Scene("As Kh", "6s 4h", "8c 5c", deck="8s 4d 9c", fault_limit=1)

    # Seat 1 goes out first, but in the same round, so the lowest seat comes first (9.4).
    scene.go("pair", {0: pairs((2, 0)), 1: FAULT})
    scene.go("give", {0: FAULT})
    assert out(scene) == [(1, "faults"), (0, "faults")]
    given, kept = scene.hand(2).split()[0], scene.hand(0).replace("-", "").strip()
    assert {given, kept} == {"As", "Kh"}
    scene.go("pair", {})

    assert dealt_out(scene) == [kept]


# Out at other times.


def test_a_player_who_goes_out_in_their_turn_is_dealt_out_after_pair_making():
    scene = Scene("Kh 3c", "2s 4h", "8c -", deck="2h 4d 9c", fault_limit=1)

    scene.go("turn", {0: FAULT})
    # No penalty card for a player who is out, and pair-making for the card on the pile first.
    assert scene.heard("penalty") == []
    assert dealt_out(scene) == []
    scene.go("pair", {1: pairs((1, 0))})
    scene.go("pair", {})

    assert dealt_out(scene) == ["Kh"]


def test_a_pass_without_room_for_the_penalty_puts_a_player_out():
    scene = Scene("Kh 3c", "2s 4h", "8c -", deck="2h 4d 9c")

    scene.go("turn", {0: FAULT})

    assert out(scene) == [(0, "hand_full")]


def test_a_player_who_goes_out_in_an_effect_is_dealt_out_before_the_next_effect():
    scene = Scene("Kh 3c", "6s 4h", "8c -", deck="6h 4d 9c", fault_limit=1)

    scene.go("pair", {1: pairs((1, 0))})
    scene.go("six", {0: FAULT})

    assert dealt_out(scene) == ["Kh"]
    scene.go("pair", {})
    scene.go("pair", {})
    assert scene.game.to_act() == {1: "six"}


def test_a_hand_from_pair_making_waits_also_while_another_one_is_dealt_out():
    # Seat 2 goes out in pair-making, and seat 0 in the effect that follows it.
    scene = Scene("Kh -", "6s 4h", "8c 5d", "10c -", deck="6h 4d 9c", fault_limit=1)

    scene.go("pair", {2: pairs((2, 0)), 1: pairs((1, 0))})
    scene.go("pair", {})
    scene.go("six", {0: FAULT})
    assert dealt_out(scene) == ["Kh"]
    scene.go("six", {1: look(1, 1)})

    assert dealt_out(scene) == ["Kh", "8c"]


def test_whoever_goes_out_while_a_hand_is_dealt_out_waits():
    scene = Scene("6d Kh", "6s 4h", "8c 5c", deck="10h 4d 9c", fault_limit=1)

    scene.go("shuffle", {1: FAULT})
    scene.go("pair", {0: pairs((0, 0))})
    scene.go("six", {0: FAULT})
    assert dealt_out(scene) == ["6s", "4h"]
    scene.go("pair", {})

    assert dealt_out(scene) == ["6s", "4h", "Kh"]


def test_the_number_of_rounds_is_the_same_for_a_card_that_is_dealt_out():
    scene = Scene("2d - -", "6s 4h -", "8c - -", deck="10h 4d 9c", fault_limit=1, pair_rounds=1)

    scene.go("shuffle", {1: FAULT})
    scene.go("pair", {0: pairs((0, 0))})

    assert scene.hand(0) == "2d 4d -"
    assert dealt_out(scene) == ["6s", "4h"]
    assert scene.game.to_act() == {0: "pair", 2: "pair"}


@pytest.mark.parametrize("phase", ["shuffle", "call"])
def test_a_player_who_goes_out_at_the_end_of_a_turn_is_dealt_out_at_once(phase: str):
    scene = Scene("Kh 3c", "6s 4h", "8c -", deck="10h 4d 9c", fault_limit=1, turns_before_call=0)

    scene.go(phase, {0: FAULT})

    assert dealt_out(scene) == ["Kh"]
    scene.go("pair", {})
    scene.go("pair", {})
    assert scene.game.to_act() == {1: "turn"}


def test_a_player_who_goes_out_in_the_first_look_is_dealt_out_before_the_first_turn():
    scene = Scene("Kh 3c", "6s 4h", "8c 4c", deck="10h 9d 9c", looks="0 - 0", fault_limit=1)

    # Until the first turn, the dealer counts as the active player.
    assert scene.sees(0)["active"] == 2
    assert scene.sees(0)["now"]["priority"] == [0, 2]
    assert dealt_out(scene) == ["6s"]
    scene.go("turn")
    assert dealt_out(scene) == ["6s", "4h"]
    assert scene.game.to_act() == {0: "turn"}
    scene.end_turn()
    assert scene.game.to_act() == {2: "turn"}


def test_hands_of_one_round_are_dealt_out_by_seat():
    scene = Scene("Kh -", "6s 4h", "8c -", "10c 5d", deck="As 4d 9c", fault_limit=1)

    # Seat 3 goes out as its hand is full, and seats 1 and 2 because of a fault.
    scene.go("pair", {1: FAULT, 2: FAULT, 3: pairs((3, 0))})
    scene.go("pair", {})
    for _ in range(4):
        scene.go("pair", {})

    assert dealt_out(scene) == ["6s", "4h", "8c", "10c", "5d"]


def test_a_full_hand_and_a_fault_in_one_round_are_dealt_out_by_seat():
    scene = Scene("Kh 3c", "6s 4h", "8c -", deck="As 4d 9c", fault_limit=1)

    scene.go("pair", {0: pairs((0, 0)), 1: FAULT})
    scene.go("pair", {})

    assert out(scene) == [(1, "faults"), (0, "hand_full")]
    assert dealt_out(scene) == ["Kh"]


def test_whoever_went_out_in_an_earlier_round_is_dealt_out_first():
    scene = Scene("Kh -", "6s 4h", "8c 3d", "10c 5d", deck="As 4d 9c", fault_limit=1)

    scene.go("pair", {3: pairs((3, 0))})
    scene.go("pair", {1: FAULT})
    # A round without a try ends pair-making.
    scene.go("pair", {})
    scene.go("pair", {})

    assert dealt_out(scene)[:3] == ["10c", "5d", "6s"]


# Until one is left.


def test_play_ends_when_one_player_is_left_and_the_hands_are_dealt_out():
    scene = Scene("Kh 6d -", "8s 4h -", "8c - -", deck="10h 4d 9c", fault_limit=1)

    scene.go("shuffle", {1: FAULT, 2: FAULT})
    scene.go("pair", {0: pairs((0, 0))})
    while not scene.game.is_over():
        assert set(scene.game.to_act()) == {0}
        scene.go("pair", {})

    assert dealt_out(scene) == ["8s", "4h", "8c"]
    outcome = scene.game.outcome()
    assert outcome.reason == "last_player"
    assert outcome.ranks == (1, 2, 2)
    assert outcome.scores == (13 + 6 + 4, 12, 8)
    assert outcome.forfeits == (1, 2)


def test_play_goes_on_for_the_last_player_until_every_hand_is_dealt_out():
    # Seat 2 goes out in pair-making and waits. Seat 0 goes out in its effect.
    scene = Scene("Kh -", "6s 4h", "8c 5d", deck="6h 4d 9c", fault_limit=1)

    scene.go("pair", {2: pairs((2, 0)), 1: pairs((1, 0))})
    scene.go("pair", {})
    scene.go("six", {0: FAULT})
    scene.go("pair", {})

    assert dealt_out(scene) == ["Kh"]
    assert scene.game.to_act() == {1: "six"}


def test_everybody_can_go_out_at_the_same_time():
    scene = Scene("Kh 6d", "8s 4h", deck="10h 4d 9c", fault_limit=1)

    scene.go("shuffle", {0: FAULT, 1: FAULT})

    assert scene.game.is_over()
    assert dealt_out(scene) == ["Kh", "6d", "8s", "4h"]
    assert scene.game.outcome().ranks == (1, 1)
    assert scene.game.outcome().scores == (19, 12)


def test_hands_are_dealt_out_also_after_play_has_ended():
    scene = Scene("As -", "7s 4h", "Kh 8d", deck="As 4d 9c")

    # Seat 0 has no cards any more, and seat 2 goes out in the same round.
    scene.go("pair", {0: pairs((0, 0)), 2: pairs((2, 0))})
    scene.go("pair", {})
    assert dealt_out(scene) == ["Kh"]
    scene.go("pair", {})
    # The pairs still count.
    assert dealt_out(scene) == ["Kh", "8d"]
    scene.go("pair", {})

    assert scene.game.is_over()
    assert scene.game.outcome().reason == "empty_hand"
    assert scene.game.outcome().scores == (0, 11, 21)


def test_cards_are_dealt_out_with_pair_making_also_when_no_card_is_left():
    scene = Scene("2d - -", "5h - -", "Qd Kc -", deck="9s", fault_limit=1)

    scene.go("pair", {2: FAULT})
    assert dealt_out(scene) == ["Qd"]
    # Seat 1 gets the nine from the pile, and there is no card for seat 0.
    scene.go("pair", {0: pairs((0, 0)), 1: pairs((1, 0))})

    assert [scene.hand(seat) for seat in (0, 1)] == ["2d - -", "5h 9s -"]
    assert dealt_out(scene) == ["Qd", "Kc"]
    assert scene.game.to_act() == {0: "pair", 1: "pair"}


def test_a_pair_after_the_end_counts_but_has_no_effect():
    scene = Scene("As -", "7s 4h", "7h 8d", deck="As 4d 9c")

    scene.go("pair", {0: pairs((0, 0)), 2: pairs((2, 0))})
    scene.go("pair", {})
    scene.go("pair", {1: pairs((1, 0))})
    scene.go("pair", {})
    scene.go("pair", {})

    assert scene.game.is_over()
    assert scene.hand(1) == "- 4h"
    assert len(scene.heard("looked")) == 3


@pytest.mark.parametrize("phase", ["first_look", "turn", "pair", "shuffle"])
def test_a_bot_that_is_taken_out_of_the_match_is_out(phase: str):
    looks = "out 0 0" if phase == "first_look" else "0 0 0"
    scene = Scene("Kh 6d", "8s 4h", "8c -", deck="10h 4d 9c", looks=looks)

    if phase != "first_look":
        scene.go(phase, {0: OUT})

    assert out(scene) == [(0, "forfeit")]
    assert scene.game.outcome().scores[0] == 19
    assert scene.game.outcome().forfeits == (0,)
