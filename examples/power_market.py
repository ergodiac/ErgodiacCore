"""Power market: one player trades electricity with a battery.

Each period has one price, in dollars for a unit of electricity. The player sees the price of the
last period and sends a list of orders. An empty list means no trade. An order is an object such as

    {"side": "buy", "quantity": 3, "limit": 41.25}

- `side` is "buy" or "sell", `quantity` is a whole number from 1 to the capacity of the battery, and
  `limit` is a price in dollars with at most two decimals. It may be negative.
- Then the price of the new period is drawn. It moves back towards the usual price by a fifth of the
  distance, and by a random amount. It may be negative: then buyers are paid, and sellers pay.
- The orders are filled one at a time, as listed, all at that same price. A buy order is filled if
  the price is at or below its limit, and a sell order if the price is at or above its limit.
- An order is filled as far as the battery allows, and the rest is cancelled. Nothing is kept for
  the next period.

The score is the money at the end, in dollars. Electricity left in the battery counts at the last
price, so it costs money if that price is negative. Money starts at 0 and may become negative. The
score of a player who forfeits is at most 0, which is the score for doing nothing.
"""

from collections.abc import Mapping
from typing import Any

from pydantic import Field

from ergodiac.core.env import (
    Environment,
    InputModel,
    LegalAction,
    Outcome,
    Properties,
    Turn,
    allow_any,
)

HIGHEST_LIMIT = 10_000  # dollars, above or below zero


class PowerMarketConfig(InputModel):
    """The settings that an organiser can change. Prices are in cents, so that they are exact."""

    periods: int = Field(default=48, ge=1, le=5000, description="The number of periods.")
    capacity: int = Field(default=10, ge=1, le=1000, description="Units that the battery holds.")
    most_orders: int = Field(default=5, ge=1, le=100, description="Orders allowed in a period.")
    usual_price: int = Field(default=4000, ge=0, le=100_000, description="Usual price, in cents.")
    biggest_move: int = Field(
        default=2500, ge=0, le=100_000, description="Largest random move in a period, in cents."
    )


def to_cents(dollars: float) -> int:
    """Turn a price in dollars into whole cents, which add up exactly."""
    return round(dollars * 100)


def is_price(value: object) -> bool:
    """Say whether a value from a bot is a price in dollars that an order may have."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return False
    # 1.1 * 100 is not exactly 110, so compare in dollars and not in cents.
    return -HIGHEST_LIMIT <= value <= HIGHEST_LIMIT and to_cents(value) / 100 == value


class PowerMarket(Environment[PowerMarketConfig]):
    """One match."""

    properties = Properties(name="power_market", rules_version=1, min_players=1, max_players=1)

    def setup(self) -> None:
        self.price = self.config.usual_price  # in cents, like `money`
        self.money = 0
        self.stored = 0
        self.periods_played = 0
        self.fills: list[dict[str, object]] = []
        self.forfeited = False

    def to_act(self) -> dict[int, str]:
        return {0: "trade"}

    def observe(self, seat: int) -> dict[str, object]:
        return {
            **self.state(),
            "capacity": self.config.capacity,
            "most_orders": self.config.most_orders,
            "highest_limit": HIGHEST_LIMIT,
        }

    def legal(self, seat: int) -> list[LegalAction]:
        return [allow_any("trade")]

    def default_action(self, seat: int) -> dict[str, object]:
        return {"kind": "trade", "orders": []}

    def refuse(self, seat: int, action: Mapping[str, object]) -> str | None:
        orders = action.get("orders")
        if set(action) != {"kind", "orders"} or not isinstance(orders, list):
            return "a trade needs a list of orders, and nothing else"
        if len(orders) > self.config.most_orders:
            return f"at most {self.config.most_orders} orders are allowed"
        for number, order in enumerate(orders, start=1):
            if problem := self.refuse_order(order):
                return f"order {number}: {problem}"
        return None

    def refuse_order(self, order: object) -> str | None:
        """Say what is wrong with one order, or return `None`."""
        if not isinstance(order, dict) or set(order) != {"side", "quantity", "limit"}:
            return "it needs side, quantity and limit, and nothing else"
        if order["side"] not in ("buy", "sell"):
            return "side must be buy or sell"
        quantity = order["quantity"]
        if type(quantity) is not int or not 1 <= quantity <= self.config.capacity:
            return f"quantity must be a whole number from 1 to {self.config.capacity}"
        if not is_price(order["limit"]):
            return f"limit must have at most two decimals, within {HIGHEST_LIMIT} of zero"
        return None

    def apply(self, turn: Turn) -> None:
        if turn.forfeits:
            self.forfeited = True
            return
        self.move_price()
        self.fills = [self.fill(order) for order in turn.actions[0]["orders"]]
        self.periods_played += 1
        self.emit("period_finished", {"price": self.price / 100, "fills": self.fills})

    def move_price(self) -> None:
        """Draw the price of the new period."""
        move = self.config.biggest_move
        self.price += (self.config.usual_price - self.price) // 5
        self.price += self.rng.stream("price").randint(-move, move)

    def fill(self, order: Mapping[str, Any]) -> dict[str, object]:
        """Fill one order as far as the price and the battery allow."""
        limit = to_cents(order["limit"])
        quantity = order["quantity"]
        if order["side"] == "buy":
            traded = min(quantity, self.config.capacity - self.stored) if self.price <= limit else 0
            self.stored += traded
            self.money -= traded * self.price
        else:
            traded = min(quantity, self.stored) if self.price >= limit else 0
            self.stored -= traded
            self.money += traded * self.price
        return {**order, "traded": traded}

    def is_over(self) -> bool:
        return self.forfeited or self.periods_played == self.config.periods

    def outcome(self) -> Outcome:
        worth = self.money + self.stored * self.price
        if self.forfeited:
            return Outcome(scores=(min(worth, 0) / 100,), reason="forfeit")
        reason = "all_periods_played" if self.is_over() else "unfinished"
        return Outcome(scores=(worth / 100,), reason=reason)

    def state(self) -> dict[str, object]:
        return {
            "price": self.price / 100,
            "money": self.money / 100,
            "stored": self.stored,
            "periods_left": self.config.periods - self.periods_played,
            "fills": self.fills,
        }
