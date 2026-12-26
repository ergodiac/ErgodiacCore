"""Mistakes that this package finds itself. Their text explains them, so no traceback is needed."""

__all__ = ["BotError", "MoveError", "describe"]


class BotError(Exception):
    """The bot has a mistake, which the text explains to its author."""


class MoveError(BotError):
    """What `act` returned cannot be sent."""


def describe(value: object) -> str:
    """Say what a value is, such as `a list`."""
    name = type(value).__name__
    return f"{'an' if name[0].lower() in 'aeio' else 'a'} {name}"
