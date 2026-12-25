"""The rules of sealed bid, worked out by hand."""

from typing import Any

from sealed_bid import SealedBid, SealedBidConfig

from ergodiac.core.boundary import Reply
from ergodiac.core.env import Turn
from ergodiac.core.local import connect
from ergodiac.core.rng import Rng
from ergodiac.core.seeds import MasterSeed

SEED = MasterSeed("5e" * 32).game_seed()


def new_host(settings: dict[str, Any]) -> Any:
    """Run the game as a match would. `Any` lets the tests look inside the plain data."""
    return connect(SealedBid, settings)


def new_game(**settings: int) -> SealedBid:
    game = SealedBid(SealedBidConfig(**settings), 2, Rng(SEED))
    game.setup()
    return game


def play_round(game: SealedBid, cards: list[int], bids: list[int]) -> None:
    game.cards = cards
    actions = {seat: {"kind": "bid", "points": bid} for seat, bid in enumerate(bids)}
    game.apply(Turn(actions=actions, faults={}, forfeits=frozenset()))


def test_higher_bidder_wins_the_opponents_card_and_both_pay():
    game = new_game()
    play_round(game, cards=[2, 9], bids=[3, 1])
    assert game.points == [-3 + 9, -1]
    play_round(game, cards=[4, 7], bids=[0, 5])
    assert game.points == [6, -1 - 5 + 4]


def test_equal_bids_are_paid_and_win_nothing():
    game = new_game()
    play_round(game, cards=[2, 9], bids=[4, 4])
    assert game.points == [-4, -4]


def test_the_match_ends_after_the_last_round():
    game = new_game(rounds=2)
    play_round(game, cards=[2, 9], bids=[1, 0])
    assert not game.is_over()
    play_round(game, cards=[3, 3], bids=[0, 1])
    assert game.is_over()
    assert game.outcome().scores == (8, 2)
    assert game.outcome().reason == "all_rounds_played"


def test_cards_and_bids_stay_within_the_settings():
    host = new_host({"rounds": 200, "highest_card": 3, "highest_bid": 2})
    position = host.start(2, SEED)
    seen = set()
    while not position.over:
        assert host.problem(0, {"kind": "bid", "points": 2}) is None
        assert host.problem(0, {"kind": "bid", "points": 3}) is not None
        assert host.problem(0, {"kind": "bid", "points": -1}) is not None
        seen |= {request.observation["card"] for request in position.requests}
        position = host.step([Reply(seat=r.seat, action=r.default) for r in position.requests])
    assert seen == {1, 2, 3}


def test_a_player_who_forfeits_ends_below_the_other_even_when_ahead():
    host = new_host({"rounds": 3})
    position = host.start(2, SEED)
    # Player 0 wins a card for 1 point, and player 1 pays nothing.
    position = host.step(
        [
            Reply(seat=0, action={"kind": "bid", "points": 1}),
            Reply(seat=1, action={"kind": "bid", "points": 0}),
        ]
    )
    assert position.state["points"][0] >= position.state["points"][1]
    position = host.step(
        [Reply(seat=0, forfeit=True), Reply(seat=1, action={"kind": "bid", "points": 5})]
    )
    assert position.over
    assert position.outcome.scores == (-15, 0)
    assert position.outcome.reason == "forfeit"
    assert position.outcome.forfeits == (0,)


def test_a_player_who_paid_the_most_still_beats_one_who_forfeits():
    game = new_game(rounds=3)
    play_round(game, cards=[2, 9], bids=[5, 5])
    play_round(game, cards=[2, 9], bids=[5, 5])
    game.apply(Turn(actions={}, faults={}, forfeits=frozenset({1})))
    assert game.outcome().scores == (-10, -15)


def test_two_forfeits_at_once_are_a_draw():
    host = new_host({"rounds": 3})
    host.start(2, SEED)
    position = host.step([Reply(seat=0, forfeit=True), Reply(seat=1, forfeit=True)])
    assert position.over
    assert position.outcome.scores == (-15, -15)


def test_a_match_that_stops_part_way_counts_the_points_so_far():
    game = new_game()
    assert game.outcome().scores == (0, 0)
    play_round(game, cards=[2, 9], bids=[3, 1])
    assert game.outcome().scores == (6, -1)
    assert game.outcome().reason == "unfinished"


def test_a_player_sees_only_their_own_card_until_the_round_ends():
    game = new_game()
    game.cards = [2, 9]
    assert game.observe(0)["card"] == 2
    before = game.observe(0), game.legal(0)
    game.cards = [2, 5]
    assert (game.observe(0), game.legal(0)) == before
    play_round(game, cards=[2, 9], bids=[3, 1])
    assert game.observe(0)["last_round"] == {"cards": [2, 9], "bids": [3, 1], "winner": 0}


def test_the_state_hides_each_card_from_the_other_player():
    host = new_host({"rounds": 1})
    position = host.start(2, SEED)
    cards = [request.observation["card"] for request in position.requests]
    assert position.state["cards"] == [
        {"$hidden": {"visible_to": [seat], "value": card}} for seat, card in enumerate(cards)
    ]
    position = host.step([Reply(seat=r.seat, action=r.default) for r in position.requests])
    assert position.state["cards"] == cards
    assert position.events[0].payload["cards"] == cards
