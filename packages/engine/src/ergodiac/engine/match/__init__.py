"""Plays a match between bots. The rules are in `specs/match/README.md`."""

from ergodiac.engine.match.loop import MatchReport, play_match
from ergodiac.engine.match.rerun import RerunError, play_again
from ergodiac.engine.match.settings import BotVersion, MatchSettings

__all__ = [
    "BotVersion",
    "MatchReport",
    "MatchSettings",
    "RerunError",
    "play_again",
    "play_match",
]
