"""Starts a real bot program, sends it lines and reads its answers with the core's own code."""

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from textwrap import dedent, indent
from typing import Any

from ergodiac.core.clock import Clock, ClockRecord
from ergodiac.core.legal import LegalAction, Number
from ergodiac.core.messages import (
    Act,
    End,
    Event,
    EventItem,
    GameInfo,
    Hello,
    decode_reply,
    encode,
)

LEGAL = (LegalAction(kind="take", fields={"count": Number(min=1, max=3)}),)
CLOCK = Clock(handshake_ms=20_000, per_move_ms=20_000, bank_ms=0)


def hello(clock=CLOCK, **changes):
    fields: dict[str, Any] = {
        "protocol": 1,
        "match_id": "m",
        "game": GameInfo(name="take_stones", version="0", rules_version=1),
        "seat": 1,
        "players": 2,
        "seed": "5a" * 32,
        "config": {"stones": 15},
        "clock": ClockRecord.of(clock),
        "observation": "recent",
    }
    return encode(Hello(**(fields | changes)))


def act(number, legal=LEGAL, time_ms=20_000, bank_ms=0, **observation):
    return encode(
        Act(
            id=number,
            step=number * 2,
            phase="take",
            observation=observation or {"stones": 15},
            legal=legal,
            time_ms=time_ms,
            bank_ms=bank_ms,
        )
    )


def event(kind="taken", **payload):
    return encode(Event(events=(EventItem(kind=kind, payload=payload),)))


END = encode(End(score=1.0, rank=1, reason="last_stone", forfeited=False))


def changed(line, **fields):
    """Add fields to a message, also some that the core does not know."""
    return json.dumps(json.loads(line) | fields).encode() + b"\n"


def bot(methods, before="", after=""):
    """Write a bot, from the text of its methods."""
    code = indent(dedent(methods).strip(), "    ")
    return "\n".join(
        [
            "from ergodiac.sdk import Bot, run",
            dedent(before),
            f"class MyBot(Bot):\n{code}\n",
            "if __name__ == '__main__':",
            f"    run(MyBot)\n{indent(dedent(after), '    ')}",
        ]
    )


def read(line):
    """Check a line with the core's own rules, and return it as plain data."""
    decode_reply(line)
    return json.loads(line)


@dataclass
class Talk:
    """What a bot program did: its messages, its log and its exit code."""

    messages: list[dict[str, Any]]
    log: str
    code: int

    @property
    def types(self):
        return [message["type"] for message in self.messages]

    @property
    def actions(self):
        return [message["action"] for message in self.messages if message["type"] == "action"]

    @property
    def errors(self):
        """The number of the request, if there is one, and the text of each error."""
        return [(m.get("id"), m["message"]) for m in self.messages if m["type"] == "error"]


def start(folder: Path, source: str, *arguments: str, python: tuple[str, ...] = (), **options: Any):
    """Run a bot program until it ends. What `python` holds comes before the name of the file."""
    (folder / "bot.py").write_text(source, encoding="utf-8")
    kept = {name: value for name, value in os.environ.items() if not name.startswith("PYTHON")}
    return subprocess.run(
        [sys.executable, *python, "bot.py", *arguments],
        cwd=folder,
        env=kept | options.pop("env", {}),
        capture_output=True,
        timeout=60,
        check=False,
        **options,
    )


def talk(folder: Path, source: str, *sent: bytes, encoding: str | None = None) -> Talk:
    """Run a bot with these lines as its input, which then closes."""
    env = {} if encoding is None else {"PYTHONIOENCODING": encoding, "PYTHONUTF8": "0"}
    done = start(folder, source, input=b"".join(sent), env=env)
    lines = done.stdout.splitlines()
    # The engine skips what comes before the first message. After it, every line must be a message.
    first = next((i for i, line in enumerate(lines) if line.startswith(b'{"type":')), len(lines))
    return Talk([read(line) for line in lines[first:]], done.stderr.decode(), done.returncode)
