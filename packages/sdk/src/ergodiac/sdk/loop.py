"""Plays one match: reads the engine's messages and calls the bot."""

import json
import sys
from collections.abc import Callable, Iterable
from random import Random
from typing import Any, BinaryIO, Final, ParamSpec, TypeVar, final

from ergodiac.sdk.bot import Bot, Request
from ergodiac.sdk.move import clean_move
from ergodiac.sdk.report import explain, report, watch
from ergodiac.sdk.streams import saved_messages, take_streams
from ergodiac.sdk.version import __version__

__all__ = ["run"]

# Python 3.11 has no shorter way to write these.
P = ParamSpec("P")
T = TypeVar("T")

_PROTOCOL: Final = 1
_MAX_TEXT: Final = 64
# When the start takes too long, the engine ends the bot at once. The report must come before that.
_START: Final = 0.9


def run(bot: type[Bot]) -> None:
    """Play one match. Call this at the end of the bot's file, with the class itself.

    ```python
    if __name__ == "__main__":
        run(MyBot)
    ```

    From here on, `print()` writes to the bot's log, and `input()` does not work.

    An error in `act` costs that move, and the match goes on. An error in `events` costs the next
    move. An error at the start ends the program.

    To look for a mistake, start the bot with the saved messages of a match: `python bot.py
    bot0.jsonl`. It then answers them without a time limit, and `input()` and `breakpoint()` work.

    Args:
        bot: The class of the bot, and not an object: `run(MyBot)`, not `run(MyBot())`.

    Raises:
        TypeError: If `bot` is not a class that inherits from `Bot`, or has no method `act`.
        SystemExit: If the bot failed at the start or the end of the match, or was started by hand
            without the messages of a match.
    """
    bot = _checked(bot)
    saved = saved_messages()
    source, sink = take_streams(connected=saved is None)
    try:
        if saved is None:
            fine = _Match(bot, sink, timed=True).play(source)
        else:
            fine = _Match(bot, sink, timed=False).play(saved)
    except OSError:
        return  # The engine has closed the match. An error in the bot's own code never gets here.
    if not fine:
        sys.exit(1)


def _checked(bot: object) -> type[Bot]:
    """Explain what is wrong to an author who does not use a type checker."""
    if not isinstance(bot, type):
        name = type(bot).__name__
        message = f"run() needs the class and not an object: run({name}), not run({name}())"
        raise TypeError(message)
    name = bot.__name__
    if not issubclass(bot, Bot):
        message = f"the class {name} must inherit from Bot: class {name}(Bot)"
        raise TypeError(message)
    if bot.act is Bot.act:
        message = f"the class {name} needs a method: def act(self, request)"
        raise TypeError(message)
    return bot


def _line(message: dict[str, Any]) -> bytes:
    return json.dumps(message, separators=(",", ":"), allow_nan=False).encode() + b"\n"


@final
class _Match:
    """The bot's side of one match."""

    def __init__(self, bot_class: type[Bot], sink: BinaryIO, *, timed: bool) -> None:
        self._class = bot_class
        self._sink = sink
        self._timed = timed
        self._bot: Bot | None = None
        self._time_ms: float = 0  # What is left for the current message.
        self._failed: str | None = None  # The error in `events` that the next move pays for.

    def play(self, source: Iterable[bytes]) -> bool:
        """Answer messages until the match is over.

        Args:
            source: The lines from the engine.

        Returns:
            Whether the bot worked at the start and at the end.
        """
        for line in source:
            message: dict[str, Any] = json.loads(line)
            kind = message.get("type")
            if kind == "hello" and self._bot is None:
                if not self._start(message):
                    return False
            elif self._bot is None:
                continue
            elif kind == "act":
                self._act(self._bot, message)
            elif kind == "event":
                _, error = self._call("events()", self._bot.events, message["events"])
                self._failed = self._failed or error
            elif kind == "end":
                _, error = self._call("end()", self._bot.end, message)
                return error is None
        return True

    def _start(self, hello: dict[str, Any]) -> bool:
        # The bot may have printed the start of a line before `run`. The engine skips that line.
        _ = self._sink.write(b"\n")
        if hello["protocol"] != _PROTOCOL:
            self._send({"type": "error", "message": f"this bot speaks protocol {_PROTOCOL} only"})
            return False
        # Without a call of `super().__init__()`, a bot works as well.
        bot = self._class.__new__(self._class)
        bot.info = hello
        clock = hello["clock"]
        self._time_ms = clock["handshake_ms"] * _START
        bot.rng = Random(hello["seed"])  # noqa: S311  # reason: a bot's choices, repeatable from its seed
        _, error = self._call("__init__()", bot.__init__)
        if error is None:
            _, error = self._call("start()", bot.start)
        if error is not None:
            self._send({"type": "error", "message": error})
            return False
        self._bot = bot
        self._time_ms = clock["per_move_ms"] + clock["bank_ms"]
        name = self._class.__name__[:_MAX_TEXT]
        self._send({"type": "ready", "name": name, "sdk": f"python/{__version__}"[:_MAX_TEXT]})
        return True

    def _act(self, bot: Bot, message: dict[str, Any]) -> None:
        number, step = message["id"], message.get("step", 0)
        request = Request(
            observation=message["observation"],
            legal=message["legal"],
            time_ms=message["time_ms"],
            bank_ms=message["bank_ms"],
            default=message.get("default"),
            phase=message.get("phase", ""),
            step=step,
            id=number,
            rng=bot.rng,
        )
        self._time_ms = request.time_ms + request.bank_ms
        error, self._failed = self._failed, None
        if error is None:
            line, error = self._call(f"act() in step {step}", self._choose, bot, request)
            if line is not None:
                self._write(line)
        if error is not None:
            self._send({"type": "error", "id": number, "message": error})

    @staticmethod
    def _choose(bot: Bot, request: Request) -> bytes:
        """Ask the bot, and write its answer as a line."""
        return _line({"type": "action", "id": request.id, "action": clean_move(bot.act(request))})

    def _call(
        self, what: str, call: Callable[P, T], *args: P.args, **kwargs: P.kwargs
    ) -> tuple[T | None, str | None]:
        """Call the bot's own code. If it fails, write that to the log.

        Returns:
            The result and the error. One of them is None.
        """
        try:
            with watch(self._time_ms if self._timed else None):
                return call(*args, **kwargs), None
        except Exception as error:  # noqa: BLE001  # reason: the bot's own code can fail in any way
            report(what, error)
            return None, explain(error)

    def _send(self, message: dict[str, Any]) -> None:
        self._write(_line(message))

    def _write(self, line: bytes) -> None:
        _ = self._sink.write(line)
        self._sink.flush()
