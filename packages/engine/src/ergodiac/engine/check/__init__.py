"""Tests a game against the rules in `specs/games/README.md`.

It needs Hypothesis: `pip install "ergodiac-engine[check]"`. A game that passes was tested on random
matches. It may still have a fault that none of them showed.
"""

from ergodiac.engine.check.report import CODES, Finding, Report, Steps
from ergodiac.engine.check.run import check_game
from ergodiac.engine.check.table import Player, PlayerError

__all__ = ["CODES", "Finding", "Player", "PlayerError", "Report", "Steps", "check_game"]
