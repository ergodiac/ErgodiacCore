"""How long a bot has to answer."""

from typing import Annotated, Literal, Self

from pydantic import Field

from ergodiac.core.models import InputModel, OutputModel

__all__ = ["Clock", "ClockRecord"]

type Milliseconds = Annotated[int, Field(ge=0)]


class Clock(InputModel):
    """The time limits of a match.

    Each move has its own allowance. Time over that comes out of the bank, as with a chess clock.
    When both are used up, the move is late.

    Attributes:
        mode: What is measured. `wall_clock` is time that passes, and `cpu_time` is time that the
            bot's processes spend computing.
        handshake_ms: The time to start up and answer the first message.
        per_move_ms: The allowance for each move.
        bank_ms: The extra time for the whole match.
    """

    mode: Literal["wall_clock", "cpu_time"] = "wall_clock"
    handshake_ms: Milliseconds
    per_move_ms: Milliseconds
    bank_ms: Milliseconds


class ClockRecord(OutputModel):
    """The time limits of a match, as bots and replays are told them.

    Time over a move's allowance comes out of the bank. When both are used up, the move is late.

    Attributes:
        mode: What is measured.
        handshake_ms: The time to start up and answer the first message.
        per_move_ms: The allowance for each move.
        bank_ms: The extra time for the whole match.
    """

    # A plain string, so that an older reader accepts a mode that is added later.
    mode: Annotated[str, Field(description="Known: wall_clock, cpu_time.")] = "wall_clock"
    handshake_ms: Milliseconds
    per_move_ms: Milliseconds
    bank_ms: Milliseconds

    @classmethod
    def of(cls, clock: Clock) -> Self:
        """Copy the settings of a match.

        Args:
            clock: The settings.

        Returns:
            The record.
        """
        return cls.model_validate(clock.model_dump())
