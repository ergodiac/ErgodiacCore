"""Plays one match: reads the engine's messages and calls the bot."""

import json
import sys
from bdb import BdbQuit
from collections.abc import Callable, Iterable
from random import Random
from typing import Any, Final, TypeVar, final

from ergodiac.sdk import saved
from ergodiac.sdk.bot import Bot, Request
from ergodiac.sdk.errors import BotError, describe
from ergodiac.sdk.move import action_line
from ergodiac.sdk.report import Log, explain
from ergodiac.sdk.streams import take_streams, write_all
from ergodiac.sdk.version import __version__

__all__ = ["run"]

# Python 3.11 has no shorter way to write this.
T = TypeVar("T")

_PROTOCOL: Final = 1
# What the engine itself says has a kind that starts like this.
_NOTICE: Final = "ergodiac."
_MAX_TEXT: Final = 64
# When the start takes too long, the engine ends the bot at once. The report must come before that.
_START: Final = 0.9
_PATIENCE_S: Final = 3
_NO_HELLO: Final = (
    "No message has come from the engine. Did your code read the input before run(), for example"
    " with input()?\n"
)
_BY_HAND: Final = """\
This bot waits for the messages of a match, which a program must send.
To play a match:              ergodiac match GAME {bot}
To play saved messages again: python -m ergodiac.sdk {bot} matches/0001/bot0.jsonl"""


def run(bot: type[Bot]) -> None:
    """Play one match. Call this at the end of the bot's file, with the class itself.

    ```python
    if __name__ == "__main__":
        run(MyBot)
    ```

    From here on, `print()` writes to the bot's log, and `input()` does not work.

    An error in `act` costs that move, and the match goes on. An error in `events` costs the next
    move. An error at the start ends the program. `sys.exit()` counts as an error too.

    To look for a mistake, run the bot with the saved messages of a match: `python -m ergodiac.sdk
    bot.py bot0.jsonl`. There is then no time limit, `input()` and `breakpoint()` work, and
    `sys.exit()` ends the bot.

    Args:
        bot: The class of the bot, and not an object: `run(MyBot)`, not `run(MyBot())`.

    Raises:
        TypeError: If `bot` is not a class that inherits from `Bot`, or has no method `act`.
        SystemExit: If the bot failed at the start or the end of the match, or was started by hand
            without the messages of a match.
    """
    bot = _checked(bot)
    if not saved.messages and sys.stdin.isatty():
        # As it was typed, so that the commands work in the same folder.
        name = sys.argv[0]
        sys.exit(_BY_HAND.format(bot=f'"{name}"' if " " in name else name))
    connected = not saved.messages
    streams = take_streams(connected=connected)
    log = Log(streams.log, connected=connected)
    match = _Match(bot, streams.output, log, connected=connected)
    try:
        fine = match.play(streams.source if connected else saved.messages)
    except OSError:
        return  # The engine has closed the input or the output, so the match is over for this bot.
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


@final
class _Match:
    """The bot's side of one match."""

    def __init__(self, bot_class: type[Bot], output: int, log: Log, *, connected: bool) -> None:
        self._class = bot_class
        self._output = output
        self._log = log
        self._connected = connected
        self._bot: Bot | None = None
        self._rng = Random()  # noqa: S311  # reason: `hello` brings the bot's own seed
        self._time_ms: float = 0  # What is left for the current message.
        self._steps: dict[int, int] = {}  # The step of each request.
        self._failed: str | None = None  # The error in `events` that the next move pays for.

    def play(self, source: Iterable[bytes]) -> bool:
        """Answer messages until the match is over.

        Args:
            source: The lines from the engine.

        Returns:
            Whether the bot worked at the start and at the end.
        """
        silence = self._log.write_later(_PATIENCE_S, _NO_HELLO)
        for line in source:
            message: dict[str, Any] = json.loads(line)
            kind = message.get("type")
            if kind == "hello" and self._bot is None:
                silence.cancel()
                if not self._start(message):
                    return False
            elif self._bot is None:
                continue
            elif kind == "act":
                self._act(self._bot, message)
            elif kind == "event":
                self._events(self._bot, message["events"])
            elif kind == "end":
                return self._end(self._bot, message)
        if self._bot is None:
            silence.cancel()
            self._log.write(_NO_HELLO)
        return True

    def _start(self, hello: dict[str, Any]) -> bool:
        # The bot may have printed the start of a line before `run`. The engine skips that line.
        write_all(self._output, b"\n")
        if hello["protocol"] != _PROTOCOL:
            self._send({"type": "error", "message": f"this bot speaks protocol {_PROTOCOL} only"})
            return False
        # Without a call of `super().__init__()`, a bot works as well.
        bot = self._class.__new__(self._class)
        self._rng = Random(hello["seed"])  # noqa: S311  # reason: a bot's choices, repeatable from its seed
        bot.info, bot.rng = hello, self._rng
        clock = hello["clock"]
        self._time_ms = clock["handshake_ms"] * _START

        def create() -> None:
            bot.__init__()
            _check_names(bot, "start", "act", "events", "end")

        def start() -> None:
            bot.start()
            _check_names(bot, "act", "events", "end")

        _, error = self._call("__init__()", create)
        if error is None:
            _, error = self._call("start()", start)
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
        self._steps[number] = step
        request = Request(
            observation=message["observation"],
            legal=message["legal"],
            time_ms=message["time_ms"],
            bank_ms=message["bank_ms"],
            default=message.get("default"),
            phase=message.get("phase", ""),
            step=step,
            id=number,
            rng=self._rng,
        )
        self._time_ms = request.time_ms + request.bank_ms

        def choose() -> bytes:
            _check_names(bot, "act")
            return action_line(number, bot.act(request))

        error, self._failed = self._failed, None
        if error is None:
            line, error = self._call(f"act() in step {step}", choose)
            if line is not None:
                write_all(self._output, line)
        if error is not None:
            self._send({"type": "error", "id": number, "message": error})

    def _events(self, bot: Bot, events: list[dict[str, Any]]) -> None:
        # A bot that reads the game's events must not fail on a notice, which has other fields. It
        # gets one after each failure, so every failure would cause the next.
        own = [event for event in events if not event["kind"].startswith(_NOTICE)]
        for event in events:
            if event["kind"].startswith(_NOTICE):
                self._log.notice(event, self._steps)

        def learn() -> None:
            _check_names(bot, "events")
            bot.events(own)

        if own:
            _, error = self._call("events()", learn)
            self._failed = self._failed or error

    def _end(self, bot: Bot, message: dict[str, Any]) -> bool:
        def finish() -> None:
            _check_names(bot, "end")
            bot.end(message)

        _, error = self._call("end()", finish)
        return error is None

    def _call(self, what: str, call: Callable[[], T]) -> tuple[T | None, str | None]:
        """Call the bot's own code. If it fails, write that to the log.

        Returns:
            The result and the error. One of them is None.
        """
        try:
            with self._log.watch(self._time_ms):
                return call(), None
        except KeyboardInterrupt:
            raise
        except (SystemExit, BdbQuit) as error:
            if not self._connected:
                sys.exit(None)  # A person has left the debugger.
            return self._failure(what, error)
        except BaseException as error:  # noqa: BLE001  # reason: also `sys.exit()` costs only one move
            return self._failure(what, error)

    def _failure(self, what: str, error: BaseException) -> tuple[None, str]:
        self._log.report(what, error)
        return None, explain(error)

    def _send(self, message: dict[str, Any]) -> None:
        write_all(self._output, json.dumps(message, separators=(",", ":")).encode() + b"\n")


def _check_names(bot: Bot, *names: str) -> None:
    """Find a value that hides a method. Python's own message would name neither."""
    for name in names:
        value: object = getattr(bot, name)
        if not callable(value):
            message = (
                f"you stored {describe(value)} in self.{name}, which is the name of a method."
                " Use another name"
            )
            raise BotError(message)
