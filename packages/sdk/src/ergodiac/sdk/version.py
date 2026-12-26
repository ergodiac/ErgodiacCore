"""The version of the SDK."""

from importlib.metadata import PackageNotFoundError, version

__all__ = ["__version__"]

try:
    __version__ = version("ergodiac-sdk")
except PackageNotFoundError:
    # The folder was copied or shown to a bot, without the files of an installation.
    __version__ = "unknown"
