"""Sections 2, 3, 6, 7, 11 and 12 of the rules: turns, the call, the end and the score."""

import pytest
from scene import FAULT, Scene, look, pairs

from ergodiac.core.boundary import ConfigError
from ergodiac.core.local import new_game
from ergodiac.games.kaboom import Kaboom, KaboomConfig

SHUFFLE = {"kind": "shuffle"}
CALL = {"kind": "call"}


def seats(scene: Scene) -> list[int]:
    return [event["seat"] for event in scene.heard("turn")]


def test_the_deal_and_the_first_look():
    game = new_game(Kaboom, KaboomConfig(dealt=3, dealer=1), players=3)
    everything = [*game.match.table.deck, *(c for s in range(3) for c in game.match.table.cards(s))]

    assert len(everything) == 54
    assert [game.match.table.held(seat) for seat in range(3)] == [[0, 1, 2]] * 3
    assert game.match.table.pile == []
    assert game.to_act() == dict.fromkeys(range(3), "first_look")


def test_settings_that_do_not_fit_the_players_are_refused():
    with pytest.raises(ConfigError, match="the last seat is 1"):
        new_game(Kaboom, KaboomConfig(dealer=2), players=2)


def test_the_first_look_is_private_and_the_seat_after_the_dealer_begins():
    scene = Scene("As 2s", "3s 4s", "5s 6s", looks="1 0 1", deck="9c")

    assert [scene.knows(seat) for seat in range(3)] == [
        {(0, 1): "2s"},
        {(1, 0): "3s"},
        {(2, 1): "6s"},
    ]
    assert scene.heard("looked")[0] == {
        "seat": 0,
        "place": {"seat": 0, "pos": 1},
        "why": "first_look",
    }
    assert scene.told[0][0] == {
        "at": 1,
        "kind": "seen",
        "place": {"seat": 0, "pos": 1},
        "card": "2s",
    }
    assert scene.game.to_act() == {0: "turn"}


def test_a_drawn_card_is_placed():
    scene = Scene("Ks 3h", "7h -", deck="9c 2h 4s", pile="4d")

    assert scene.sees(0)["now"] == {"drawn": "9c"}
    assert scene.sees(1)["now"] == {}
    scene.go("turn", {0: {"kind": "place"}})

    assert scene.table.pile == ["4d", "9c"]
    assert scene.heard("placed") == [{"seat": 0, "card": "9c", "why": "play", "place": None}]
    scene.end_turn()
    assert scene.game.to_act() == {1: "turn"}
    assert scene.hand(0) == "Ks 3h"


def test_a_drawn_card_is_swapped_for_one_in_the_hand():
    scene = Scene("4h Ks", "7h -", deck="9c 2h", pile="2d")

    scene.go("turn", {0: {"kind": "swap", "pos": 0}})

    assert scene.hand(0) == "9c Ks"
    assert scene.table.pile == ["2d", "4h"]
    assert scene.heard("placed") == [
        {"seat": 0, "card": "4h", "why": "swap", "place": {"seat": 0, "pos": 0}}
    ]
    assert scene.knows(0) == {(0, 0): "9c"}
    assert scene.table.known[0][0, 0].how == "drawn"
    assert (0, 0) not in scene.knows(1)


def test_an_empty_position_cannot_take_the_drawn_card():
    scene = Scene("4h -", "7h -", deck="9c 2h")

    assert not scene.allows(0, {"kind": "swap", "pos": 1})


# The shuffle step.


def test_everybody_forgets_a_shuffled_hand():
    scene = Scene("Ks - 3h 7d", "Qc 4d - -", deck="9s 9c")
    scene.table.learn([1], (0, 2), "looked", 1)

    scene.go("shuffle", {0: SHUFFLE})

    assert sorted(scene.hand(0).split()) == ["-", "3h", "7d", "Ks"]
    assert scene.table.held(0) == [0, 2, 3]
    assert scene.knows(0) == {}
    assert scene.knows(1) == {(1, 0): "Qc"}
    (entry,) = scene.sees(1)["hand_history"]
    assert entry == {"seat": 0, "cards": ["3h"], "size": 3, "at": 6}
    assert scene.heard("shuffled") == [{"seat": 0}]


# The call.


def test_the_call_needs_enough_turns_of_everybody():
    scene = Scene("As -", "2s -", "3s -", deck="9c 9d 9h 9s 10s 10c", turns_before_call=2)

    scene.go("call")

    assert scene.game.to_act() == {2: "call"}
    assert seats(scene) == [0, 1, 2, 0, 1, 2]


def test_everybody_else_has_one_more_turn_after_a_call():
    scene = Scene("As 2h", "2s 5h", "3s -", deck="9c 9d 9h 9s 10s", turns_before_call=0)

    scene.go("shuffle", {0: SHUFFLE})
    scene.go("call", {0: CALL})
    assert scene.sees(1)["caller"] == 0
    scene.go("shuffle")
    # The caller does not shuffle, and nobody else can call.
    assert scene.game.to_act() == {1: "shuffle", 2: "shuffle"}
    scene.go("shuffle", {})
    assert scene.game.to_act() == {2: "turn"}
    # After the last turn there is no shuffle step.
    scene.go("turn", {})
    scene.go("pair", {})

    assert scene.game.is_over()
    assert scene.heard("ended")[0]["why"] == "called"
    assert seats(scene) == [0, 1, 2]


def test_the_hand_of_the_caller_is_not_protected():
    scene = Scene("As Js", "2s 5h", deck="9c Jd 9h", turns_before_call=0)

    scene.go("call", {0: CALL})
    scene.go("pair", {0: pairs((0, 1))})
    scene.go("jack", {1: {"kind": "swap", "pos": 0, "at": {"seat": 0, "pos": 0}}})
    scene.go("jack", {})

    assert scene.game.is_over()
    assert scene.hand(0).split()[0] == "2s"


def test_a_pass_counts_as_a_turn():
    scene = Scene("As - -", "2s - -", deck="9c 9d 9h", turns_before_call=1)

    scene.go("turn", {0: FAULT})
    scene.go("call")

    assert scene.game.to_act() == {1: "call"}


# The end.


def test_play_ends_when_somebody_has_no_cards_and_the_lowest_score_wins():
    scene = Scene("6d -", "Jo -", "10d -", "7s -", deck="6s 9c")

    scene.go("pair", {0: pairs((0, 0))})
    # This pair-making goes on to its end, and then there are no effects.
    scene.go("pair", {})

    assert scene.game.is_over()
    outcome = scene.game.outcome()
    assert outcome.scores == (0, -1, 10, 7)
    assert outcome.ranks == (2, 1, 4, 3)
    assert outcome.reason == "empty_hand"
    assert scene.heard("ended") == [
        {"why": "empty_hand", "hands": [[None, None], ["Jo", None], ["10d", None], ["7s", None]]}
    ]


def test_a_penalty_card_keeps_a_hand_from_being_empty():
    scene = Scene("2d -", "8h -", "5s Qd", deck="8s 4c 9c")

    scene.go("pair", {1: pairs((2, 0), (1, 0))})
    scene.go("pair", {})

    assert scene.hand(1) == "4c -"
    assert not scene.game.is_over()


def test_a_penalty_after_the_hand_was_empty_does_not_stop_the_end():
    scene = Scene("8d -", "5s 3s", deck="8s 4c 9c 9d", faults_per_card=1)

    scene.go("pair", {0: pairs((0, 0))})
    scene.go("pair", {0: FAULT})

    assert scene.hand(0) == "4c -"
    assert scene.game.is_over()
    assert scene.game.outcome().reason == "empty_hand"


@pytest.mark.parametrize(("cap", "turns"), [(1, 6), (2, 9)])
def test_the_last_turn_after_the_cap_is_the_dealers_next(cap: int, turns: int):
    deck = "9c 9d 9h 9s 10s 10c 10d 10h 5h 5d"
    scene = Scene("As -", "2s -", "3s -", deck=deck, turn_cap=cap, turns_before_call=0)

    called: list[str] = []
    while not scene.game.is_over():
        called += [phase for phase in scene.game.to_act().values() if phase == "call"]
        scene.go(next(iter(scene.game.to_act().values())), {})

    assert len(seats(scene)) == turns
    assert scene.game.outcome().reason == "turn_cap"
    # Nobody may call in the turn that reaches the cap, or later.
    assert len(called) == 3 * cap - 1


def test_the_cap_is_reached_in_the_turn_of_another_dealer():
    scene = Scene("As -", "2s -", deck="9c 9d 9h 9s 10s", dealer=0, turn_cap=1)

    while not scene.game.is_over():
        scene.go(next(iter(scene.game.to_act().values())), {})

    assert seats(scene) == [1, 0, 1, 0]


def test_play_ends_at_the_cap_when_the_turn_would_pass_a_dealer_who_is_out():
    deck = "9c 9d 9h 9s 10s 10c 10d 10h 5h 5d"
    scene = Scene("As -", "2s -", "3s -", deck=deck, turn_cap=2, looks="0 0 out")

    while not scene.game.is_over():
        scene.go(next(iter(scene.game.to_act().values())), {})

    assert seats(scene) == [0, 1, 0, 1, 0, 1]
    assert scene.game.outcome().reason == "turn_cap"


def test_the_pile_is_used_again_when_the_deck_is_empty():
    scene = Scene("As -", "2s -", deck="", pile="2d 9c Ks 4c")

    assert scene.table.pile == ["4c"]
    drawn = scene.sees(0)["now"]["drawn"]
    assert sorted([*scene.table.deck, drawn]) == ["2d", "9c", "Ks"]
    assert scene.sees(1)["pile_history"] == [["2d", "4c", "9c", "Ks"]]
    assert scene.heard("recycled") == [{"cards": 3}]


def test_the_pile_is_shuffled_before_it_is_used_again():
    drawn = {
        Scene("As -", "2s -", pile="2d 9c Ks 4c", seed=seed).sees(0)["now"]["drawn"]
        for seed in range(12)
    }

    assert drawn == {"2d", "9c", "Ks"}


def test_play_ends_when_no_card_can_be_drawn():
    scene = Scene("As -", "2s -", deck="", pile="Ks")

    assert scene.game.is_over()
    assert scene.game.outcome().reason == "no_cards"
    assert scene.game.outcome().scores == (1, 2)


def test_a_turn_without_a_card_to_draw_counts():
    scene = Scene("As -", "2s -", deck="", pile="Ks")

    assert scene.match.turns == [1, 0]
    assert scene.heard("turn") == [{"seat": 0}]
    assert scene.heard("drew") == []


def test_play_ends_after_a_round_whose_penalties_cannot_be_dealt():
    scene = Scene("2d - -", "5h Kc -", "Qd - -", deck="6s")

    scene.go("pair", {1: pairs((1, 0))})

    assert scene.game.is_over()
    assert scene.game.outcome().reason == "no_cards"
    assert scene.hand(1) == "5h Kc -"


def test_a_full_hand_puts_a_player_out_also_without_a_card_to_deal():
    # Seat 1 has room, but there is no card. Seat 2 has none, and would be out with any card.
    scene = Scene("2d -", "5h -", "Qd Kc", deck="6s")

    scene.go("pair", {1: pairs((1, 0)), 2: pairs((2, 0))})

    assert scene.heard("out") == [{"seat": 2, "why": "hand_full"}]
    assert scene.match.ending == "no_cards"


def test_the_first_reason_to_end_counts():
    # The hand of seat 0 is empty after the first round. In the second, seat 1 gets the last card of
    # the deck, seat 0 the only one that the pile gives back, and none is left for seat 2.
    scene = Scene("6d - -", "5h Kc -", "Qd - -", deck="6s 9c", faults_per_card=1)

    scene.go("pair", {0: pairs((0, 0))})
    scene.go("pair", {1: pairs((1, 0)), 0: FAULT, 2: FAULT})

    assert [scene.hand(seat) for seat in range(3)] == ["6s - -", "5h Kc 9c", "Qd - -"]
    assert scene.game.is_over()
    assert scene.game.outcome().reason == "empty_hand"


# The score.


def test_equal_scores_share_a_rank():
    scene = Scene("2h -", "2c -", "5d -", "4s 6h", deck="", pile="Ks")

    assert scene.game.outcome().ranks == (1, 1, 3, 4)


def test_a_match_that_is_stopped_early_counts_the_hands_as_they_lie():
    scene = Scene("2h -", "Kd -", deck="Ks 9c")

    outcome = scene.game.outcome()

    assert outcome.scores == (2, 13)
    assert outcome.reason == "unfinished"


# The log.


def test_the_log_holds_the_last_public_events_and_the_private_ones_between_them():
    scene = Scene("2h 6c", "Kd -", deck="6d 9c", log=3)

    scene.go("six", {0: look(0, 1)})

    mine, theirs = scene.sees(0)["log"], scene.sees(1)["log"]
    assert [event["kind"] for event in theirs] == ["drew", "placed", "looked"]
    assert [event["kind"] for event in mine] == ["drew", "drawn", "placed", "looked", "seen"]
    assert [event["at"] for event in mine] == [4, 4, 5, 6, 6]
    assert scene.sees(1)["clock"] == 6


def test_a_private_event_leaves_the_log_with_its_public_one():
    scene = Scene("2h 6c", "Kd -", deck="6d 9c", log=1)

    assert [event["kind"] for event in scene.sees(0)["log"]] == ["drew", "drawn"]
    scene.go("turn", {0: {"kind": "place"}})
    assert [event["kind"] for event in scene.sees(0)["log"]] == ["placed"]
