"""The game checker on whole games: every broken one is caught, and every correct one passes.

Each game takes seconds, so they run at the same time in several processes.
"""

import multiprocessing
import os
from collections.abc import Iterator
from concurrent.futures import Future, ProcessPoolExecutor

import pytest
from broken_games import ALSO, BROKEN, CORRECT
from kuhn_poker import KuhnPoker
from more_games import (
    MORE_ALSO,
    MORE_BROKEN,
    MORE_CORRECT,
    TRADE,
    FaultShowsCard,
    SecretOrders,
    Trades,
)
from power_market import PowerMarket
from sealed_bid import SealedBid
from take_stones import TakeStones

from ergodiac.core.env.game import GameClass
from ergodiac.engine.check import Report, check_game

EXAMPLES: dict[GameClass, dict[str, object]] = {
    TakeStones: {},
    SealedBid: {"rounds": 4},
    KuhnPoker: {"hands": 5},
    PowerMarket: {"periods": 10},
}
RIGHT: dict[GameClass, dict[str, object]] = {
    **{game: {} for game in (*CORRECT, *MORE_CORRECT)},
    **EXAMPLES,
}
WRONG = [
    (code, game)
    for broken in (BROKEN, MORE_BROKEN)
    for code, games in broken.items()
    for game in games
]
ALLOWED = ALSO | MORE_ALSO
# A slow game, or one that never ends, takes long, and any match shows its mistake. A mistake that
# only the last state shows is rare.
MATCHES = {"speed": 3, "ends": 4, "markers": 30}
# It needs a fault, and then a change to the card of that player.
RARE: dict[GameClass, int] = {FaultShowsCard: 60}


def examples(game: GameClass) -> list[dict[str, object]]:
    if game is PowerMarket:
        return [{"kind": "trade", "orders": [{"side": "buy", "quantity": 1, "limit": 60}]}]
    if issubclass(game, SecretOrders):
        return [{"kind": "order", "count": 5}]
    return [TRADE] if issubclass(game, Trades) else []


@pytest.fixture(scope="module")
def reports() -> Iterator[dict[GameClass, Future[Report]]]:
    # A copy of a process that has threads could stop for ever, so start new ones.
    context = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(os.cpu_count(), mp_context=context) as pool:
        started = {
            game: pool.submit(check_game, game, config, examples=examples(game), matches=15)
            for game, config in RIGHT.items()
        }
        # The longest first, so that nothing waits for them at the end.
        for code, game in sorted(WRONG, key=lambda wrong: wrong[0] not in {"ends", "speed"}):
            matches = RARE.get(game, MATCHES.get(code, 15))
            started[game] = pool.submit(
                check_game, game, examples=examples(game), matches=matches, shorten=0
            )
        yield started
        pool.shutdown(cancel_futures=True)


@pytest.mark.parametrize("game", RIGHT)
def test_a_correct_game_passes(reports: dict[GameClass, Future[Report]], game: GameClass):
    report = reports[game].result()
    assert report.passed, str(report)


@pytest.mark.parametrize(("code", "game"), WRONG)
def test_a_broken_game_is_caught(
    reports: dict[GameClass, Future[Report]], code: str, game: GameClass
):
    report = reports[game].result()
    found = {finding.code for finding in report.findings}
    assert found, str(report)
    assert found <= {code} | ALLOWED.get(game, set()), str(report)
    assert not report.passed
