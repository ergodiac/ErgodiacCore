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
RIGHT: dict[GameClass, dict[str, object]] = {**{game: {} for game in CORRECT}, **EXAMPLES}
WRONG = [(code, game) for code, games in BROKEN.items() for game in games]
# A slow game, or one that never ends, takes long, and any match shows its mistake. A mistake that
# only the last state shows is rare.
MATCHES = {"speed": 3, "ends": 8, "markers": 30}


@pytest.fixture(scope="module")
def reports() -> Iterator[dict[GameClass, Future[Report]]]:
    # A copy of a process that has threads could stop for ever, so start new ones.
    context = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(os.cpu_count(), mp_context=context) as pool:
        started = {
            game: pool.submit(check_game, game, config, matches=15)
            for game, config in RIGHT.items()
        }
        for code, game in WRONG:
            started[game] = pool.submit(check_game, game, matches=MATCHES.get(code, 15), shorten=0)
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
    assert found <= {code} | ALSO.get(game, set()), str(report)
    assert not report.passed
