"""Section 4 of the rules: pair-making.

Seat 0 has the turn, so the priority order is 1, 2, 3, 0.
"""

from typing import Any

import pytest
from scene import FAULT, Scene, pairs

from ergodiac.core.env import Turn


def test_a_pair_of_the_players_own():
    scene = Scene("Kc 8h", "5s -", deck="8s 9c 9d")

    scene.go("pair", {0: pairs((0, 1))})

    assert scene.table.pile == ["8s", "8h"]
    assert scene.hand(0) == "Kc -"
    assert scene.heard("tried") == [
        {"seat": 0, "place": {"seat": 0, "pos": 1}, "card": "8h", "right": True}
    ]
    assert scene.heard("placed")[1:] == [
        {"seat": 0, "card": "8h", "why": "pair", "place": {"seat": 0, "pos": 1}}
    ]


def test_a_pair_from_another_hand_is_paid_with_a_card():
    scene = Scene("Ks 3h", "Qd 8c", deck="8s 9c 9d")

    scene.go("pair", {0: pairs((1, 1))})
    assert scene.game.to_act() == {0: "give"}
    assert scene.sees(0)["now"] == {"owed": [{"seat": 1, "pos": 1}]}
    scene.go("give", {0: {"kind": "give", "positions": [0]}})

    assert scene.hand(0) == "- 3h"
    assert scene.hand(1) == "Qd Ks"
    assert scene.heard("given") == [{"seat": 0, "pos": 0, "place": {"seat": 1, "pos": 1}}]
    # Seat 0 still knows its king, and nobody else does.
    assert scene.knows(0) == {(1, 1): "Ks"}
    assert scene.knows(1) == {(1, 0): "Qd"}


def test_a_wrong_try_shows_the_card_and_costs_one():
    scene = Scene("Ks 3h - -", "9h - - -", "Qc - - -", deck="8s 6h 9c")

    scene.go("pair", {0: pairs((0, 0))})

    assert scene.hand(0) == "Ks 3h 6h -"
    assert scene.table.pile == ["8s"]
    assert scene.heard("penalty") == [{"seat": 0, "pos": 2, "why": "wrong_try"}]
    assert all(scene.table.known[seat][0, 0].how == "tried" for seat in range(3))
    assert all((0, 2) not in scene.table.known[seat] for seat in range(3))


def test_pair_making_ends_after_a_round_without_a_try():
    scene = Scene("Kc 8h", "5s -", deck="8s 9c 9d")

    scene.go("pair", {0: pairs((0, 1))})
    assert scene.sees(1)["now"] == {"round": 2, "priority": [1, 0]}
    scene.go("pair", {})

    assert scene.game.to_act() == {0: "shuffle", 1: "shuffle"}


def test_pair_making_ends_after_the_last_round_allowed():
    scene = Scene("Ks 3h - -", "9h - - -", deck="3d 6h 6s 9c", pair_rounds=2)

    scene.go("pair", {0: pairs((0, 0))})
    scene.go("pair", {0: pairs((0, 0))})

    assert scene.hand(0) == "Ks 3h 6h 6s"
    assert scene.game.to_act() == {0: "shuffle", 1: "shuffle"}


# Contests.


def test_a_contest_goes_to_the_earliest_entry():
    scene = Scene("2s 5c", "Kd -", "5h -", "4d 8c", deck="8s 6s 9c")

    scene.go("pair", {0: pairs((3, 1)), 1: pairs((2, 0), (3, 1))})
    scene.go("give", {0: {"kind": "give", "positions": [0]}})

    assert scene.hand(0) == "- 5c"
    assert scene.hand(1) == "Kd 6s"
    assert scene.hand(3) == "4d 2s"
    entries = [{"seat": 3, "pos": 1}]
    assert scene.told[1][1:] == [{"at": 7, "kind": "contest_lost", "entries": entries}]


def test_then_to_whoever_does_not_know_the_card():
    scene = Scene("2d -", "Ks 2c", "3d Qh", "8c -", deck="8s 9c 9d")
    scene.table.learn([1], (3, 0), "looked", 1)

    scene.go("pair", {1: pairs((3, 0)), 2: pairs((3, 0))})

    assert scene.game.to_act() == {2: "give"}


def test_then_to_whoever_learnt_it_last():
    scene = Scene("2d -", "Ks 2c", "3d Qh", "8c -", deck="8s 9c 9d")
    scene.table.learn([1], (3, 0), "looked", 1)
    scene.table.learn([2], (3, 0), "looked", 2)

    scene.go("pair", {1: pairs((3, 0)), 2: pairs((3, 0))})

    assert scene.game.to_act() == {2: "give"}


@pytest.mark.parametrize("known", [True, False])
def test_then_to_the_first_in_priority_order(*, known: bool):
    scene = Scene("2d 3s", "Ks 2c", "3d Qh", "8c -", deck="8s 9c 9d")
    if known:
        scene.table.learn([0, 1, 2], (3, 0), "tried", 1)

    scene.go("pair", {0: pairs((3, 0)), 1: pairs((3, 0)), 2: pairs((3, 0))})

    assert scene.game.to_act() == {1: "give"}


def test_entries_keep_their_numbers_after_a_lost_contest():
    # Seat 1 loses its first entry. Its second one is still a second entry, so it loses again.
    scene = Scene("2d 3s", "Ks 2c", "8c 8h", "8d 9s", deck="8s 9c 9d")
    scene.table.learn([1], (2, 0), "looked", 1)

    scene.go("pair", {1: pairs((2, 0), (2, 1)), 0: pairs((2, 0)), 3: pairs((2, 1))})

    assert scene.game.to_act() == {0: "give", 3: "give"}


def test_a_look_in_this_round_does_not_change_a_contest():
    # Everybody sees the five of seat 3 in this round, but contests were decided before.
    scene = Scene("2d 3s", "Ks 2c", "3d Qh", "5d 8c", deck="8s 9c 9d 9h")
    scene.table.learn([1], (3, 1), "looked", 1)

    scene.go("pair", {2: pairs((3, 0), (3, 1)), 1: pairs((3, 1))})

    assert scene.game.to_act() == {1: "give"}


@pytest.mark.parametrize("winner", [((3, 0), (3, 1)), ((3, 1), (3, 0))])
def test_lost_entries_tell_nothing_about_the_winner(winner: tuple[tuple[int, int], ...]):
    # Seat 1 loses both to seat 2, or one to each, and hears the same.
    scene = Scene("2d 3s", "Ks 2c", "3d Qh", "5d 4c", deck="8s 9c 9d 9h")
    scene.table.learn([1], (3, 0), "looked", 1)
    scene.table.learn([1], (3, 1), "looked", 1)

    scene.go("pair", {1: pairs((3, 1), (3, 0)), 2: pairs(*winner), 0: pairs(*winner[::-1])})

    entries = [{"seat": 3, "pos": 1}, {"seat": 3, "pos": 0}]
    assert scene.told[1][1:] == [{"at": 7, "kind": "contest_lost", "entries": entries}]


# The order of a round.


def test_first_entries_come_before_second_ones_and_effects_follow_the_order():
    scene = Scene("3h - -", "6s 4h 9h", "6d Kc -", "6c 2s -", deck="6h 9c 9d")

    scene.go("pair", {1: pairs((1, 0), (2, 0)), 2: pairs((3, 0))})
    assert scene.table.pile == ["6h", "6s", "6c", "6d"]
    scene.go(
        "give",
        {1: {"kind": "give", "positions": [2]}, 2: {"kind": "give", "positions": [1]}},
    )

    assert [scene.hand(seat) for seat in range(4)] == ["3h - -", "- 4h -", "9h - -", "Kc 2s -"]
    scene.end_turn()
    assert [event["seat"] for event in scene.heard("looked")[4:]] == [0, 1, 2, 1]


def test_hands_do_not_change_during_a_round():
    # Seat 1 takes the first card of seat 2, and seat 2 still pairs its own second card.
    scene = Scene("2d - -", "5h 3c -", "8c 8h Qs", deck="8s 9c 9d")

    scene.go("pair", {1: pairs((2, 0)), 2: pairs((2, 1))})
    scene.go("give", {1: {"kind": "give", "positions": [0]}})

    assert scene.hand(1) == "- 3c -"
    assert scene.hand(2) == "5h - Qs"


def test_a_card_that_is_given_arrives_before_a_penalty():
    scene = Scene("2d - - -", "2s 5h - -", "8c Kh - -", deck="8s 9d 9c")

    scene.go("pair", {1: pairs((2, 0)), 2: pairs((2, 1))})
    scene.go("give", {1: {"kind": "give", "positions": [0]}})

    assert scene.hand(2) == "2s Kh 9d -"


def test_penalties_for_tries_come_before_those_for_faults():
    scene = Scene("5s - -", "Kc - -", "Qd - -", "9d - -", deck="5h 4d 9c 2c", faults_per_card=1)

    scene.go("pair", {1: FAULT, 3: pairs((3, 0)), 2: pairs((3, 0))})

    assert scene.hand(2) == "Qd 4d -"
    assert scene.hand(1) == "Kc 9c -"


def test_penalties_for_faults_come_by_seat():
    scene = Scene("5s - -", "Kc - -", "Qd - -", deck="5h 4d 9c 2c", faults_per_card=1)

    scene.go("pair")
    quiet: dict[str, Any] = {"kind": "pair", "queue": []}
    scene.game.apply(Turn(actions={0: quiet}, faults={2: "timeout", 1: "timeout"}))

    assert [scene.hand(seat) for seat in (1, 2)] == ["Kc 4d -", "Qd 9c -"]


def test_penalties_come_in_the_order_of_the_tries():
    scene = Scene("Ks - -", "Kc - -", "Qd - -", deck="5h As 2s 3s 9c")

    scene.go("pair", {0: pairs((0, 0)), 1: pairs((1, 0)), 2: pairs((2, 0), (0, 0))})

    assert [scene.hand(seat) for seat in (1, 2, 0)] == ["Kc As -", "Qd 2s -", "Ks 3s -"]


# Useless entries.


def test_useless_entries_are_no_faults_and_the_others_move_up():
    scene = Scene("Kc - -", "2c Qh -", "5d - -", deck="5s 9c 9d", queue=2)

    empty, five = (2, 2), (2, 0)
    scene.go("pair", {1: pairs(empty, empty, five, five, (1, 1), (0, 0)), 0: pairs((0, 0))})

    assert scene.told[1][1:] == [{"at": 6, "kind": "useless", "empty": 2, "repeat": 1, "full": 1}]
    assert scene.told[0][2:] == []
    assert [event["place"]["seat"] for event in scene.heard("tried")] == [2, 0, 1]
    assert scene.match.in_a_row == [0, 0, 0]


def test_a_repeated_entry_behind_a_full_queue_is_a_repeat():
    # The first reason counts, also for an entry that did not fit in the first time.
    scene = Scene("Kc 4c", "2c Qh", "5d -", deck="5s 9c 9d", queue=1)

    scene.go("pair", {1: pairs((2, 0), (0, 0), (0, 0), (2, 0), (0, 1))})

    assert scene.told[1][1:] == [{"at": 6, "kind": "useless", "empty": 0, "repeat": 2, "full": 2}]


# Not enough cards.


def test_an_entry_is_skipped_without_a_free_card():
    scene = Scene("5c -", "9d Qh", "Ks -", deck="5s 9c 9h")

    scene.go("pair", {0: pairs((0, 0), (1, 0))})

    assert len(scene.heard("tried")) == 1
    assert scene.heard("penalty") == []
    assert scene.hand(0) == "- -"


def test_an_owed_card_is_not_free():
    scene = Scene("Ks -", "8c Qh", "8d 2s", deck="8s 9c 9h")

    scene.go("pair", {0: pairs((1, 0), (2, 0))})
    scene.go("give", {0: {"kind": "give", "positions": [0]}})

    assert scene.hand(1) == "Ks Qh"
    assert scene.hand(2) == "8d 2s"


def test_whoever_lost_to_a_skipped_entry_does_not_get_the_card():
    # Seat 0 wins the contest for the eight of seat 2, but has no card left for it.
    scene = Scene("8h -", "Ks 3c", "8d 2s", deck="8s 9c 9h")
    scene.table.learn([1], (2, 0), "looked", 1)

    scene.go("pair", {0: pairs((0, 0), (2, 0)), 1: pairs((1, 1), (2, 0))})

    assert [event["place"] for event in scene.heard("tried")] == [
        {"seat": 1, "pos": 1},
        {"seat": 0, "pos": 0},
    ]
    assert scene.hand(2) == "8d 2s"


def test_whoever_has_fewer_cards_than_owed_gives_all_of_them():
    # Seat 1 owes two cards. After that, seat 0 takes one of its two.
    scene = Scene("3c 4c -", "8h 2c -", "8d 8c -", deck="8s 9c 9h")

    scene.go("pair", {1: pairs((2, 0), (2, 1)), 0: pairs((0, 0), (1, 0))})
    assert scene.game.to_act() == {0: "give", 1: "give"}
    scene.go("give", {1: {"kind": "give", "positions": [1]}, 0: {"kind": "give", "positions": [0]}})

    assert scene.hand(2) == "2c - -"
    assert scene.hand(1) == "3c - -"
    assert scene.hand(0) == "9c 4c -"


def test_whoever_has_no_card_left_gives_nothing_and_is_not_asked():
    scene = Scene("3c 4c", "8h -", "8d 9s", deck="8s 9c 9h")

    scene.go("pair", {1: pairs((2, 0)), 0: pairs((1, 0))})
    assert scene.game.to_act() == {0: "give"}
    scene.go("give", {0: {"kind": "give", "positions": [0]}})

    assert scene.hand(2) == "- 9s"
    assert scene.hand(1) == "3c -"


def test_several_owed_cards_go_to_the_places_in_the_order_given():
    scene = Scene("As 2s 3s", "8c Qh -", "8d Ks -", deck="8s 9c 9h")

    scene.go("pair", {0: pairs((2, 0), (1, 0))})
    scene.go("give", {0: {"kind": "give", "positions": [2, 0]}})

    assert scene.hand(2) == "3s Ks -"
    assert scene.hand(1) == "As Qh -"


def test_whoever_was_the_first_to_owe_a_card_gives_first():
    # Seat 1 tries first, but wrongly. Seat 2 owes a card before seat 1 does, and one more after it.
    scene = Scene("8h 2c - -", "3c 4c - -", "5c 6c 7c -", "8c 8d 9h -", deck="8s 9c 9d")

    scene.go("pair", {1: pairs((0, 1), (3, 0)), 2: pairs((0, 0), (3, 1))})
    scene.go(
        "give",
        {1: {"kind": "give", "positions": [0]}, 2: {"kind": "give", "positions": [2, 0]}},
    )

    assert scene.heard("given") == [
        {"seat": 2, "pos": 2, "place": {"seat": 0, "pos": 0}},
        {"seat": 2, "pos": 0, "place": {"seat": 3, "pos": 1}},
        {"seat": 1, "pos": 0, "place": {"seat": 3, "pos": 0}},
    ]


def test_a_fault_when_a_card_is_owed_chooses_at_random():
    given: set[str] = set()
    for seed in range(12):
        scene = Scene("As 2s 3s", "8c Qh -", deck="8s 9c 9h", seed=seed)
        scene.go("pair", {0: pairs((1, 0))})
        scene.go("give", {0: FAULT})
        given.add(scene.hand(1).split()[0])

    assert given == {"As", "2s", "3s"}


# Every third fault in pair-making.


def test_every_third_fault_costs_a_card():
    scene = Scene("As - -", "2s - -", deck="9c 9d 9h 3c 9s 8c 8d 8h")

    for held in (1, 1, 2):
        scene.go("pair", {1: FAULT})
        assert len(scene.table.held(1)) == held

    assert scene.heard("penalty") == [{"seat": 1, "pos": 1, "why": "fault"}]
    assert scene.sees(1)["faults"] == {"in_a_row": 1, "pairing": 3}
