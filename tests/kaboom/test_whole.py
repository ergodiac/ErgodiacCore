"""Whole matches: what must be true after every step, whatever the players do."""

from collections import Counter
from typing import Any

import pytest
from follower import Follower, compare
from players import play

from ergodiac.games.kaboom import Kaboom
from ergodiac.games.kaboom.cards import new_deck, value

SMALL = {"dealt": 2, "hand_size": 4}
SHORT = {"turn_cap": 6, "turns_before_call": 1, "fault_limit": 3}


def check(game: Kaboom) -> None:
    table, match = game.match.table, game.match
    seats = range(game.players)
    cards = [*table.deck, *table.pile, *(card for seat in seats for card in table.cards(seat))]
    if match.drawn is not None:
        cards.append(match.drawn[1])
    assert Counter(cards) == Counter(new_deck(game.config.decks))
    for known in table.known:
        assert {place: table.at(place) for place in known} == {
            place: one.card for place, one in known.items()
        }
        assert all(one.since <= match.journal.clock for one in known.values())
    asked = game.to_act()
    assert bool(asked) != game.is_over()
    assert not set(asked) & set(match.out)
    deck = " ".join(reversed(table.deck))
    assert game.state()["deck_cards"] == {"$hidden": {"visible_to": [], "value": deck}}
    for seat in seats:
        assert len(table.old_piles) <= game.config.pile_history
        entries = Counter(entry.seat for entry in table.old_hands[seat])
        assert all(count <= game.config.hand_history for count in entries.values())


def check_end(game: Kaboom) -> None:
    outcome, table = game.outcome(), game.match.table
    out = set(outcome.forfeits)
    assert outcome.ranks is not None
    for seat in range(game.players):
        if seat in out:
            assert table.cards(seat) == []
            assert outcome.ranks[seat] == game.players - len(out) + 1
        else:
            assert outcome.scores[seat] == sum(map(value, table.cards(seat)))
            better = sum(outcome.scores[o] < outcome.scores[seat] for o in game.match.live())
            assert outcome.ranks[seat] == better + 1


@pytest.mark.parametrize("wild", [0.02, 0.2, 1.0])
@pytest.mark.parametrize("faults", [0.0, 0.05, 0.4])
@pytest.mark.parametrize("settings", [{}, SMALL, SHORT, SMALL | SHORT, {"decks": 2, "dealt": 4}])
def test_no_card_is_lost_and_every_match_ends(wild: float, faults: float, settings: dict[str, Any]):
    for players in (2, 3, 4, 6):
        steps = play(
            players,
            players=players,
            wild=wild,
            faults=faults,
            forfeits=faults / 50,
            settings=settings,
        )
        for game in steps:
            check(game)
            if game.is_over():
                check_end(game)


def test_matches_end_in_every_way():
    reasons: Counter[str] = Counter()
    for seed in range(60):
        settings = (SMALL, SHORT, SMALL | {"turns_before_call": 1})[seed % 3]
        steps = [*play(seed, faults=0.3 * (seed % 2), settings=settings, players=2 + seed % 3)]
        reasons[steps[-1].outcome().reason] += 1

    assert {"called", "turn_cap", "empty_hand", "last_player"} <= set(reasons)


@pytest.mark.parametrize("wild", [0.05, 0.3, 1.0])
@pytest.mark.parametrize("faults", [0.0, 0.05, 0.4])
@pytest.mark.parametrize(
    "settings",
    [
        {},
        SMALL | SHORT,
        {"log": 5, "hand_history": 1, "pile_history": 1},
        {"dealt": 3, "hand_size": 3, "faults_per_card": 1, "queue": 2, "pair_rounds": 2},
        {"decks": 2, "dealt": 2, "dealer": 1, "turns_before_call": 0},
    ],
)
def test_a_player_knows_what_the_events_told_and_nothing_else(
    wild: float, faults: float, settings: dict[str, Any]
):
    """The follower was written from the rules by somebody who had not seen the game's code."""
    for players in (2, 3, 5):
        followers: list[Follower] = []
        for game in play(players, players=players, wild=wild, faults=faults, settings=settings):
            everything = game.config.model_dump()
            followers = followers or [Follower(s, players, everything) for s in range(players)]
            for to, event in game.match.journal.step:
                for seat, follower in enumerate(followers):
                    if to is None or to == seat:
                        follower.hear(event)
            for seat in game.to_act():
                compare(followers[seat], game.observe(seat))
