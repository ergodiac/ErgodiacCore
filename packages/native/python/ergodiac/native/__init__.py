"""Optional Rust components for Ergodiac."""

from ergodiac.native._native import Bot, Match, version

__all__ = ["Bot", "Match", "__version__"]

__version__ = version()
