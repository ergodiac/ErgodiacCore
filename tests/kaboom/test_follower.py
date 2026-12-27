"""Tests of the follower, on short lists of events that were written by hand from the rules."""

from typing import Any

import pytest
from follower import Event, Follower, compare

THREE = {"dealt": 2, "hand_size": 4, "turns_before_call": 1}


def e(at: int, kind: str, **fields: Any) -> Event:
    return {"at": at, "kind": kind, **fields}


def at(seat: int, pos: int) -> dict[str, int]:
    return {"seat": seat, "pos": pos}


def known(seat: int, pos: int, card: str, since: int, how: str) -> Event:
    return {"seat": seat, "pos": pos, "card": card, "since": since, "how": how}


# Three players with two cards each. The dealer is seat 0, so seat 1 has the first turn. It swaps
# its 9s for a drawn 3h.
FIRST_LOOK = [
    e(1, "looked", seat=0, place=at(0, 0), why="first_look"),
    e(2, "looked", seat=1, place=at(1, 0), why="first_look"),
    e(3, "looked", seat=2, place=at(2, 1), why="first_look"),
]
SWAP = [
    e(4, "turn", seat=1),
    e(5, "drew", seat=1),
    e(6, "placed", seat=1, card="9s", why="swap", place=at(1, 0)),
]
SEEN = {
    0: e(1, "seen", place=at(0, 0), card="Qd"),
    1: e(2, "seen", place=at(1, 0), card="9s"),
    2: e(3, "seen", place=at(2, 1), card="4c"),
}
DRAWN = e(5, "drawn", card="3h")
# Seat 2 pairs the other card of seat 1, and gives its own position 1 for it.
PAIR = [
    e(7, "tried", seat=2, place=at(1, 1), card="9h", right=True),
    e(8, "placed", seat=2, card="9h", why="pair", place=at(1, 1)),
]
GIVEN = e(9, "given", seat=2, pos=1, place=at(1, 1))


def after_swap(me: int, **settings: int) -> Follower:
    follower = Follower(me, 3, THREE | settings)
    events = [*FIRST_LOOK, *SWAP]
    events.insert(me + 1, SEEN[me])
    if me == 1:
        events.insert(-1, DRAWN)
    return tell(follower, *events)


def tell(follower: Follower, *events: Event) -> Follower:
    for event in events:
        follower.hear(event)
    return follower


def test_a_swap_teaches_only_the_active_player_the_new_card():
    mine, other = after_swap(1), after_swap(2)
    assert mine.known == [known(1, 0, "3h", 5, "drawn")]
    assert other.known == [known(2, 1, "4c", 3, "looked")]
    for follower in (mine, other):
        assert follower.pile == ["9s"]
        assert follower.held == [{0, 1}] * 3
        assert (follower.deck, follower.turns, follower.clock) == (54 - 6 - 1, 1, 6)
        assert follower.priority == [2, 0, 1]


def test_a_wrong_try_shows_the_card_to_all_and_costs_a_card():
    follower = tell(
        after_swap(1),
        e(7, "tried", seat=2, place=at(0, 1), card="Kd", right=False),
        e(8, "penalty", seat=2, pos=2, why="wrong_try"),
    )
    assert follower.known == [known(0, 1, "Kd", 7, "tried"), known(1, 0, "3h", 5, "drawn")]
    assert follower.held[2] == {0, 1, 2}
    assert follower.pile == ["9s"]
    assert follower.deck == 46


def test_a_card_that_is_given_stays_known_to_those_who_knew_it():
    giver, other = tell(after_swap(2), *PAIR), tell(after_swap(0), *PAIR)
    assert giver.owed[2] == [(1, 1)]
    assert giver.held[1] == {0}
    tell(giver, GIVEN)
    tell(other, GIVEN)
    assert giver.known == [known(1, 1, "4c", 3, "looked")]
    assert other.known == [known(0, 0, "Qd", 1, "looked")]
    assert giver.owed[2] == []
    assert giver.held == other.held == [{0, 1}, {0, 1}, {0}]
    assert giver.pile == ["9s", "9h"]


def test_a_debt_that_cannot_be_paid_is_forgotten():
    follower = tell(
        after_swap(0),
        *PAIR,
        e(9, "tried", seat=1, place=at(2, 0), card="9d", right=True),
        e(10, "placed", seat=1, card="9d", why="pair", place=at(2, 0)),
        e(11, "given", seat=1, pos=0, place=at(2, 0)),
        e(12, "turn", seat=2),
    )
    assert follower.owed == [[], [], []]
    assert follower.held == [{0, 1}, set(), {0, 1}]


def test_a_jack_moves_what_is_known():
    mine, blind = after_swap(1), after_swap(0)
    swapped = e(7, "swapped", seat=0, pos=1, place=at(1, 0), why="jack")
    assert tell(mine, swapped).known == [known(0, 1, "3h", 5, "drawn")]
    assert tell(blind, swapped).known == [known(0, 0, "Qd", 1, "looked")]


def test_a_shuffle_turns_knowledge_into_history():
    mine, other = after_swap(1), after_swap(0)
    for follower in (mine, other):
        tell(follower, e(7, "shuffled", seat=1), e(8, "shuffled", seat=2))
    assert mine.known == []
    assert other.known == [known(0, 0, "Qd", 1, "looked")]
    assert mine.hand_history == [
        {"seat": 1, "cards": ["3h"], "size": 2, "at": 7},
        {"seat": 2, "cards": [], "size": 2, "at": 8},
    ]


def test_each_hand_has_its_own_length_of_history():
    follower = tell(
        after_swap(0, hand_history=1),
        e(7, "shuffled", seat=2),
        e(8, "shuffled", seat=1),
        e(9, "shuffled", seat=1),
    )
    assert [(entry["seat"], entry["at"]) for entry in follower.hand_history] == [(2, 7), (1, 9)]


def two_cards_left() -> Follower:
    """Two players with 26 cards each have just placed the last two cards of the deck."""
    return tell(
        Follower(0, 2, {"dealt": 26}),
        e(1, "turn", seat=1),
        e(2, "drew", seat=1),
        e(3, "placed", seat=1, card="Jo", why="play", place=None),
        e(4, "turn", seat=0),
        e(5, "drew", seat=0),
        e(5, "drawn", card="10h"),
        e(6, "placed", seat=0, card="10h", why="play", place=None),
        e(7, "turn", seat=1),
    )


def test_a_recycled_pile_goes_into_the_history_whole():
    follower = tell(two_cards_left(), e(8, "recycled", cards=1), e(9, "drew", seat=1))
    assert list(follower.pile_history) == [["10h", "Jo"]]
    assert follower.pile == ["10h"]
    assert follower.deck == 0


def test_an_empty_deck_gives_no_card():
    with pytest.raises(AssertionError, match="the deck is empty"):
        tell(two_cards_left(), e(8, "drew", seat=1))


@pytest.mark.parametrize(
    ("events", "problem"),
    [
        ([e(8, "shuffled", seat=0)], "its time should be 7"),
        ([e(7, "useless", empty=1, repeat=0, full=0)], "its time should be 6"),
        ([e(6, "seen", place=at(0, 1), card="Kd")], "did not look there"),
        ([e(6, "drawn", card="Kd")], "drew no card"),
        ([e(6, "useless", empty=0, repeat=0, full=0)], "at least one entry"),
        ([e(6, "contest_lost", entries=[])], "each lost entry once"),
        ([e(6, "contest_lost", entries=[at(0, 0)] * 2)], "each lost entry once"),
        ([e(7, "given", seat=2, pos=3, place=at(1, 1))], "position 3 of player 2 is empty"),
        ([*PAIR, e(9, "given", seat=0, pos=1, place=at(1, 1))], "the player owes"),
        ([PAIR[0], e(8, "turn", seat=2)], "followed by its `placed`"),
        ([PAIR[0] | {"right": False}], "the target is 9s"),
        ([PAIR[0] | {"card": "8h"}], "the target is 9s"),
        ([PAIR[0] | {"place": at(1, 0)}], "knows the card at"),
        ([e(7, "tried", seat=2, place=at(0, 1), card="3h", right=False)], "in 2 places"),
        ([e(7, "penalty", seat=2, pos=3, why="wrong_try")], "not the first empty position"),
        ([e(7, "turn", seat=0)], "not their turn"),
        ([e(7, "out", seat=2, why="hand_full")], "has an empty position"),
        ([e(7, "called", seat=2)], "cannot call"),
        ([e(7, "called", seat=1)], "too early"),
        ([e(7, "peeked", seat=1)], "no such kind"),
        ([e(7, "shuffled", seat=1, cards=["3h"])], "it should have"),
    ],
)
def test_an_event_that_cannot_be_right_is_refused(events: list[Event], problem: str):
    with pytest.raises(AssertionError, match=problem):
        tell(after_swap(1), *events)


def test_a_hand_can_be_dealt_out_before_the_first_turn():
    follower = tell(
        Follower(0, 3, THREE),
        e(1, "looked", seat=0, place=at(0, 0), why="first_look"),
        e(1, "seen", place=at(0, 0), card="6d"),
        e(2, "out", seat=1, why="forfeit"),
        e(3, "placed", seat=1, card="6s", why="dealt_out", place=at(1, 0)),
    )
    assert (follower.active, follower.priority) == (0, [2, 0])
    tell(
        follower,
        e(4, "tried", seat=0, place=at(0, 0), card="6d", right=True),
        e(5, "placed", seat=0, card="6d", why="pair", place=at(0, 0)),
        e(6, "looked", seat=0, place=at(0, 1), why="six"),
        e(6, "seen", place=at(0, 1), card="Jo"),
        e(7, "placed", seat=1, card="2s", why="dealt_out", place=at(1, 1)),
        e(8, "turn", seat=2),
    )
    assert follower.known == [known(0, 1, "Jo", 6, "looked")]
    assert follower.held == [{1}, set(), {0, 1}]


def observation() -> dict[str, Any]:
    """What seat 1 is sent when pair-making starts for the 9s."""
    return {
        "me": 1,
        "clock": 6,
        "active": 1,
        "dealer": 0,
        "caller": None,
        "turns": 1,
        "deck": 47,
        "players": [
            {"held": [0, 1], "turns": 0, "out": False},
            {"held": [0, 1], "turns": 1, "out": False},
            {"held": [0, 1], "turns": 0, "out": False},
        ],
        "faults": {"in_a_row": 0, "pairing": 0},
        "pile": ["9s"],
        "known": [known(1, 0, "3h", 5, "drawn")],
        "hand_history": [],
        "pile_history": [],
        "log": [*FIRST_LOOK[:2], SEEN[1], FIRST_LOOK[2], *SWAP[:2], DRAWN, SWAP[2]],
        "now": {"round": 1, "priority": [2, 0, 1]},
    }


def test_a_right_observation_is_accepted():
    compare(after_swap(1), observation())


def test_the_log_counts_public_events_only():
    compare(after_swap(1, log=2), observation() | {"log": [SWAP[1], DRAWN, SWAP[2]]})


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("me", 0),
        ("clock", 7),
        ("active", 2),
        ("dealer", 1),
        ("caller", 1),
        ("turns", 2),
        ("deck", 48),
        ("players", [{"held": [0], "turns": 0, "out": False}] * 3),
        ("pile", []),
        ("known", [known(1, 0, "3h", 6, "drawn")]),
        ("known", []),
        ("hand_history", [{"seat": 1, "cards": [], "size": 2, "at": 6}]),
        ("pile_history", [["9s"]]),
        ("log", []),
        ("now", {"round": 1, "priority": [0, 1, 2]}),
        ("now", {"round": 2, "priority": [2, 0, 1]}),
        ("now", {"drawn": "3h"}),
        ("now", {"owed": [at(0, 0)]}),
    ],
)
def test_a_wrong_field_is_named(field: str, value: object):
    with pytest.raises(AssertionError, match=rf"^{field}\b"):
        compare(after_swap(1), observation() | {field: value})


def test_what_a_request_is_about_is_compared():
    drew = tell(Follower(1, 3, THREE), e(1, "turn", seat=1), e(2, "drew", seat=1))
    with pytest.raises(AssertionError, match="no `drawn`"):
        compare(drew, observation())
    queen = e(7, "looked", seat=1, place=at(1, 0), why="queen")
    looks = tell(after_swap(1), queen, e(7, "seen", place=at(1, 0), card="3h"))
    assert looks.queen == [at(1, 0) | {"card": "3h"}]
    assert looks.known == [known(1, 0, "3h", 7, "looked")]
    assert tell(looks, e(8, "no_effect", seat=1, why="queen")).queen == []
