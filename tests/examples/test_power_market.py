"""The rules of the power market, worked out by hand."""

from typing import Any

import pytest
from power_market import PowerMarket, PowerMarketConfig

from ergodiac.core.boundary import Reply
from ergodiac.core.env import Turn
from ergodiac.core.local import connect, new_game
from ergodiac.core.seeds import MasterSeed

SEED = MasterSeed("5e" * 32).game_seed()


def new_host(settings: dict[str, Any]) -> Any:
    """Run the game as a match would. `Any` lets the tests look inside the plain data."""
    return connect(PowerMarket, settings)


def market(**settings: int) -> PowerMarket:
    """A market whose price does not move, unless the settings say so."""
    return new_game(PowerMarket, PowerMarketConfig(**{"biggest_move": 0, **settings}), players=1)


def hold_price(game: PowerMarket, cents: int) -> None:
    game.move_price = lambda: setattr(game, "price", cents)


def order(side: object, quantity: object, limit: object) -> dict[str, object]:
    return {"side": side, "quantity": quantity, "limit": limit}


def trade(game: PowerMarket, *orders: dict[str, object]) -> list[object]:
    """Play a period, and return how much of each order was traded."""
    action = {"kind": "trade", "orders": list(orders)}
    host = new_host(game.config.model_dump())
    host.start(1, SEED)
    assert host.problem(0, action) is None
    game.apply(Turn(actions={0: action}))
    return [fill["traded"] for fill in game.fills]


def test_buying_low_and_selling_high():
    game = market(usual_price=1925)
    assert trade(game, order("buy", 3, 20.00)) == [3]
    assert (game.money, game.stored) == (-3 * 1925, 3)
    hold_price(game, 6010)
    assert trade(game, order("sell", 2, 55.5)) == [2]
    assert (game.money, game.stored) == (-3 * 1925 + 2 * 6010, 1)
    # 62.45 dollars, and one unit left at 60.10.
    assert game.outcome().scores == (122.55,)


def test_limits_are_inclusive_and_exact_to_the_cent():
    game = market(usual_price=4110)
    assert trade(game, order("buy", 1, 41.09), order("buy", 1, 41.1)) == [0, 1]
    assert trade(game, order("sell", 1, 41.11), order("sell", 1, 41.1)) == [0, 1]


def test_the_battery_limits_what_is_traded_in_the_order_of_the_list():
    game = market(capacity=5)
    buy, sell = order("buy", 4, 100), order("sell", 3, 0)
    assert trade(game, sell, buy, buy, sell) == [0, 4, 1, 3]
    assert game.stored == 2


def test_a_negative_price_pays_the_buyer_and_costs_the_seller():
    game = market()
    hold_price(game, -550)
    assert trade(game, order("buy", 2, -5.5)) == [2]
    assert game.money == 1100
    # What is left counts at the last price, which is a cost here.
    assert game.outcome().scores == (0,)
    assert trade(game, order("sell", 1, 0)) == [0]
    assert trade(game, order("sell", 1, -6)) == [1]
    assert game.money == 550


def test_the_price_moves_back_by_a_fifth():
    game = market(usual_price=4000)
    game.price = 9000
    trade(game)
    assert game.price == 8000


def test_random_moves_stay_within_the_setting_and_can_make_the_price_negative():
    game = market(usual_price=0, biggest_move=1000, periods=200)
    lowest = 0
    while not game.is_over():
        expected = game.price + (0 - game.price) // 5
        trade(game)
        assert abs(game.price - expected) <= 1000
        lowest = min(lowest, game.price)
    assert lowest < 0


@pytest.mark.parametrize(
    "orders",
    [
        None,
        {},
        [None],
        [{"side": "buy", "quantity": 1}],
        [{**order("buy", 1, 1), "note": "extra"}],
        [order("hold", 1, 1)],
        [order("buy", 0, 1)],
        [order("buy", 11, 1)],
        [order("buy", 1.0, 1)],
        [{**order("buy", 1, 1), "quantity": True}],
        [order("buy", 1, "1.00")],
        [{**order("buy", 1, 1), "limit": True}],
        [order("buy", 1, 1.005)],
        [order("buy", 1, 10_000.01)],
        [order([], 1, 1)],
        [order("buy", 1, 1)] * 6,
    ],
)
def test_wrong_orders_are_refused(orders: object):
    host = new_host({})
    host.start(1, SEED)
    assert host.problem(0, {"kind": "trade", "orders": orders}) is not None


def test_right_orders_are_accepted():
    host = new_host({})
    host.start(1, SEED)
    orders = [order("buy", 10, 41.1), order("sell", 1, -10_000), order("buy", 1, 0.07)]
    assert host.problem(0, {"kind": "trade", "orders": orders}) is None
    assert host.problem(0, {"kind": "trade", "orders": []}) is None
    assert host.problem(0, {"kind": "trade"}) is not None
    assert host.problem(0, {"kind": "trade", "orders": [], "note": 1}) is not None


def test_every_price_in_cents_survives_the_trip_through_dollars():
    host = new_host({"most_orders": 100})
    host.start(1, SEED)
    prices = [cents / 100 for cents in range(-10_000, 10_000)]
    for first in range(0, len(prices), 100):
        orders = [order("buy", 1, price) for price in prices[first : first + 100]]
        assert host.problem(0, {"kind": "trade", "orders": orders}) is None


def test_a_refusal_names_the_order():
    host = new_host({})
    host.start(1, SEED)
    orders = [order("buy", 1, 1), order("buy", 1, 41.255)]
    found = host.problem(0, {"kind": "trade", "orders": orders})
    assert found.reason == "orders item 2: limit has more than 2 decimals"


def test_doing_nothing_scores_zero():
    host = new_host({"periods": 3})
    position = host.start(1, SEED)
    for _ in range(3):
        assert not position.over
        position = host.step([Reply(seat=0, action=position.requests[0].default)])
    assert position.over
    assert position.outcome.scores == (0,)
    assert position.outcome.reason == "all_periods_played"


def test_a_forfeit_loses_the_profit_but_not_the_loss():
    leave = Turn(forfeits=frozenset({0}))
    winning, losing = market(), market()
    winning.money, losing.money = 5000, -5000
    for game in (winning, losing):
        game.apply(leave)
        assert game.is_over()
        assert game.outcome().reason == "forfeit"
    assert winning.outcome().scores == (0,)
    assert losing.outcome().scores == (-50,)


def test_a_match_that_stops_part_way_counts_the_money_and_the_battery():
    game = market(usual_price=2000)
    assert game.outcome().scores == (0,)
    trade(game, order("buy", 2, 20))
    game.price = 2550
    assert game.outcome().scores == (11,)
    assert game.outcome().reason == "unfinished"


def test_the_player_does_not_see_the_next_price():
    """The price is drawn after the orders are sent, so no request can show it."""
    host = new_host({})
    before = host.start(1, SEED)
    after = host.step([Reply(seat=0, action=before.requests[0].default)])
    assert before.requests[0].observation["price"] == 40
    assert after.events[0].payload["price"] == after.requests[0].observation["price"] != 40
