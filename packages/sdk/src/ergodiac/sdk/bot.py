"""What the author of a bot writes and gets. The names are those of the bot protocol."""

from dataclasses import dataclass, field
from random import Random
from typing import Any

from ergodiac.sdk.choose import choose

__all__ = ["Bot", "Request"]


@dataclass(kw_only=True)
class Request:
    """A request for one move.

    To try out a bot without a match, make one yourself: `Request(observation={...}, legal=[...])`.

    Attributes:
        observation: What you see. The game's documentation explains it.
        legal: The moves that are legal now. Each entry has a `kind`, and the rule for each of its
            `fields`.
        time_ms: The time for this move, in milliseconds.
        bank_ms: What is left of your extra time for the whole match, in milliseconds.
        default: A safe move, or None if the engine did not name one. It is usually what is played
            for you if you do not answer in time.
        phase: The game's name for this part of the turn.
        step: The step of the match, from 0.
        id: The request's number.
        rng: Where `random_action` gets its random numbers. In a match it is the bot's own `rng`.
    """

    observation: dict[str, Any]
    legal: list[dict[str, Any]]
    time_ms: int = 1000
    bank_ms: int = 0
    default: dict[str, Any] | None = None
    phase: str = ""
    step: int = 0
    id: int = 1
    rng: Random = field(default_factory=Random, repr=False)

    def random_action(self) -> dict[str, Any]:
        """Choose a legal move at random. It is always short enough to be sent.

        A game can allow a kind of move without listing its choices. Such an entry of `legal` has
        `"free": true` and is never chosen. If there are no others, you get `default`.

        Returns:
            The move, which `act` can return as it is.

        Raises:
            ValueError: If no entry lists its choices and there is no `default`.
        """
        return choose(self.legal, self.default, self.rng)


class Bot:
    """A bot. Write a class that inherits from this one, with at least the method `act`.

    There is one object for the whole match, so what you store in `self` is still there at the next
    move. `info` and `rng` can already be used in `__init__`.

    Attributes:
        info: What the engine said at the start, such as `info["seat"]`, `info["players"]` and
            `info["config"]`, the game's settings.
        rng: Random numbers from the bot's own seed. A bot that uses no others plays the same way
            again when a match is repeated.
    """

    info: dict[str, Any]
    rng: Random

    def start(self) -> None:
        """Prepare for the match. The time for this is `info["clock"]["handshake_ms"]`."""

    def act(self, request: Request) -> dict[str, Any]:
        """Choose a move. Every bot needs this method.

        Args:
            request: What you see, and which moves are legal.

        Returns:
            The move, such as `{"kind": "take", "count": 2}`.
        """
        raise NotImplementedError

    def events(self, events: list[dict[str, Any]]) -> None:
        """Learn what happened. This is called between the moves, and takes time from the next one.

        You get only the events of the game. What the engine itself says, such as that your move was
        illegal, goes to the log.

        Args:
            events: What happened, in order. Each has a `kind` and a `payload`.
        """

    def end(self, result: dict[str, Any]) -> None:
        """Learn how the match ended.

        Args:
            result: Your `score` and `rank`, the `reason`, and whether you `forfeited`.
        """
