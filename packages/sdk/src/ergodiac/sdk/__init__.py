"""Write a bot for an Ergodiac competition: a class with a method `act`, and a call of `run`."""

from ergodiac.sdk.bot import Bot, Request
from ergodiac.sdk.loop import run
from ergodiac.sdk.version import __version__

__all__ = ["Bot", "Request", "__version__", "run"]
