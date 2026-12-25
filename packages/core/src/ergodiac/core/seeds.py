"""The master seed of a match, and the seeds derived from it.

The rule is in `specs/random/README.md`.
"""

import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass, field
from typing import Self, final

__all__ = ["ALGORITHM", "ALGORITHM_VERSION", "GameSeed", "MasterSeed"]

ALGORITHM = "chacha12"
ALGORITHM_VERSION = 1

_SEED = re.compile(r"[0-9a-f]{64}")
_STREAM_NAME = re.compile(r"[a-z0-9_.]{1,64}")


def _derive(key: bytes, label: str) -> bytes:
    return hmac.digest(key, label.encode(), hashlib.sha256)


def _check_seed(text: str) -> None:
    # The message leaves out the value, because it may be a real seed with a typing mistake.
    if not _SEED.fullmatch(text):
        message = "a seed is 64 lower-case hexadecimal digits"
        raise ValueError(message)


@final
@dataclass(frozen=True, slots=True)
class GameSeed:
    """The seed that a game receives. It is plain data, so it can cross to another process.

    Attributes:
        hex: The seed, as 64 hexadecimal digits. Left out of `repr`, because it is secret.
        algorithm: The random number algorithm that the game must use.
        algorithm_version: The version of that algorithm.
    """

    hex: str = field(repr=False)
    algorithm: str = ALGORITHM
    algorithm_version: int = ALGORITHM_VERSION

    def __post_init__(self) -> None:
        _check_seed(self.hex)

    def stream_key(self, name: str) -> bytes:
        """Derive the key of a named stream.

        Args:
            name: 1 to 64 characters from `a-z`, `0-9`, `_` and `.`.

        Returns:
            The 32-byte key.

        Raises:
            ValueError: If the name is not valid.
        """
        if not _STREAM_NAME.fullmatch(name):
            message = f"stream names use 1 to 64 of a-z, 0-9, '_' and '.', not {name!r}"
            raise ValueError(message)
        return _derive(bytes.fromhex(self.hex), f"ergodiac/{ALGORITHM_VERSION}/stream/{name}")


@final
@dataclass(frozen=True, slots=True)
class MasterSeed:
    """The secret behind every random value in a match.

    Anyone who holds it can work out every hidden card. Only the match loop has it during a match.

    Attributes:
        hex: The seed, as 64 hexadecimal digits. Left out of `repr`, because it is secret.
    """

    hex: str = field(repr=False)

    def __post_init__(self) -> None:
        _check_seed(self.hex)

    @classmethod
    def generate(cls) -> Self:
        """Take a new seed from the operating system's secure random source.

        Returns:
            The seed.
        """
        return cls(secrets.token_hex(32))

    def game_seed(self) -> GameSeed:
        """Derive the seed that the game receives.

        Returns:
            The game's seed.
        """
        return GameSeed(self._derived("game"))

    def bot_seed(self, seat: int) -> str:
        """Derive the seed that one bot receives.

        Args:
            seat: The player's number, from 0.

        Returns:
            The bot's seed, as 64 hexadecimal digits.

        Raises:
            ValueError: If the seat is not an integer from 0.
        """
        # `True` and `1.0` would change the label, and so the seed.
        if type(seat) is not int or seat < 0:
            message = f"seats count from 0, not {seat}"
            raise ValueError(message)
        return self._derived(f"bot/{seat}")

    def _derived(self, label: str) -> str:
        return _derive(bytes.fromhex(self.hex), f"ergodiac/{ALGORITHM_VERSION}/{label}").hex()
