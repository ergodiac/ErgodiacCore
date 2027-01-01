"""Internal hook for a caller that needs to identify a failed read of a bot."""

from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from contextvars import ContextVar


def _ordinary_read(_name: str) -> AbstractContextManager[None]:
    return nullcontext()


bot_reader = ContextVar[Callable[[str], AbstractContextManager[None]]](
    "bot_reader", default=_ordinary_read
)
