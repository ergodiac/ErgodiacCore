"""Kaboom, the reference card game."""

from importlib.metadata import version

from ergodiac.games.kaboom.config import KaboomConfig

__all__ = ["KaboomConfig", "__version__"]

__version__ = version("ergodiac-games-kaboom")
