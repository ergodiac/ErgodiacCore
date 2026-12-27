"""Kaboom, the reference card game."""

from importlib.metadata import version

from ergodiac.games.kaboom.config import KaboomConfig
from ergodiac.games.kaboom.game import Kaboom

__all__ = ["Kaboom", "KaboomConfig", "__version__"]

__version__ = version("ergodiac-games-kaboom")
