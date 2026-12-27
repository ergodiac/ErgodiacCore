"""A stand-in for the supervisor: the bots are functions, and time passes only when it is needed."""

import json
from collections import deque
from collections.abc import Callable, Iterable
from typing import Any, cast

from ergodiac.engine.supervisor import Fact, FactKind, Protections

MS = 1_000_000

# What a bot does with one message: pairs of the milliseconds that pass first, and what it then
# writes. That is a message, bytes for a line that is not one, or the name of a fact.
# `no_room` is a bot that could not start because of the machine.
type Written = dict[str, Any] | bytes | str
type Script = Callable[[dict[str, Any]], Iterable[tuple[float, Written]]]


def act(message: dict[str, Any], **changes: Any) -> dict[str, Any]:
    """The first legal action, with the first value of each field."""
    rule = message["legal"][0]
    fields = {
        name: field["options"][0] if "options" in field else field.get("min", [])
        for name, field in rule.get("fields", {}).items()
    }
    action = {"kind": rule["kind"], **fields}
    return {"type": "action", "id": message["id"], "action": action} | changes


def good(message: dict[str, Any]) -> Iterable[tuple[float, Written]]:
    """A bot that takes 1 ms and always plays the first legal action."""
    if message["type"] == "hello":
        yield 1, {"type": "ready"}
    elif message["type"] == "act":
        yield 1, act(message)


class ScriptedBot:
    def __init__(self, world: "Scripted", script: Script) -> None:
        self.world = world
        self.script = script
        self.started = world.time
        self.free = world.time  # It does one thing after another.
        self.facts: deque[Fact] = deque()
        self.final: Fact | None = None
        self.got: list[dict[str, Any]] = []
        self.awake = True
        self.pauses: list[tuple[int, bool]] = []
        self.cpu_ns = None

    def send(self, data: bytes, *, asks: bool = False) -> None:
        for line in data.splitlines():
            message = json.loads(line)
            self.got.append(message)
            for wait, written in self.script(message):
                self.free = max(self.free, self.world.time) + round(wait * MS)
                self.write(self.free, written)

    def write(self, at: int, written: Written) -> None:
        if self.final is not None:
            return
        if isinstance(written, dict):
            written = json.dumps(written).encode()
        if isinstance(written, bytes):
            self.facts.append(Fact("reply", at, written))
        elif written == "too_long":
            self.facts.append(Fact("too_long", at))
        elif written == "no_room":
            self.final = Fact("not_started", at, by_bot=False)
        else:
            self.final = Fact(cast("FactKind", written), at, detail="as the script says")

    def next_at(self) -> list[int]:
        found = [self.facts[0]] if self.facts else [self.final] if self.final else []
        return [fact.at for fact in found if fact.at > self.world.time]

    def poll(self, deadline: int) -> Fact | None:
        now = min(self.world.time, deadline)
        if self.facts and self.facts[0].at <= now:
            return self.facts.popleft()
        if not self.facts and self.final and self.final.at <= now:
            return self.final
        return Fact("timeout", deadline) if self.world.time >= deadline else None

    def judge_unread(self, at: int) -> Fact | None:
        return None

    def pause(self) -> None:
        self.awake = False
        self.pauses.append((self.world.time, False))

    def resume(self) -> None:
        self.awake = True
        self.pauses.append((self.world.time, True))

    def end(self) -> None:
        self.final = self.final or Fact("exited", self.world.time)

    def take_log(self) -> bytes:
        return b""


class Scripted:
    """The supervisor. Time jumps to the next thing that happens."""

    protections = Protections(*[True] * 8)

    def __init__(self, *scripts: Script) -> None:
        self.report: dict[str, Any] = {"launcher": "scripted"}
        self.scripts = scripts
        self.time = 1_000 * MS
        self.bots: list[ScriptedBot] = []
        self.stopped = False

    def start(self) -> list[ScriptedBot]:
        self.bots = [ScriptedBot(self, script) for script in self.scripts]
        return self.bots

    def now(self) -> int:
        return self.time

    def changes(self) -> int:
        return 0

    def wait(self, seen: int, until: int) -> None:
        self.time = min([until, *(at for bot in self.bots for at in bot.next_at())])

    def stop(self, grace_ms: int) -> list[bool]:
        self.stopped = True
        return [False for _ in self.bots]
