"""Finds out whether the fence holds, by trying to get out of it."""

import json
import os
import pickle
import secrets
import shutil
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Generator, Iterable
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress
from pathlib import Path
from platform import machine
from selectors import EVENT_READ, DefaultSelector
from tempfile import TemporaryDirectory, TemporaryFile
from typing import IO, cast, final

from ergodiac.engine.supervisor.choice import make_supervisor
from ergodiac.engine.supervisor.facts import Bot, Fact, FactKind, Supervisor
from ergodiac.engine.supervisor.launch import BotProgram, Endable, Launcher, Limits, Protections
from ergodiac.engine.supervisor.plan import Plan
from ergodiac.engine.supervisor.probe import Told
from ergodiac.engine.supervisor.seccomp import CALLS

__all__ = ["try_out"]

_SECONDS = 10
_MEMORY = 200 << 20
_PROCESSES = 8
_LIMITS = Limits(memory_bytes=_MEMORY, processes=_PROCESSES)

type _Answer = dict[str, object]
type _Problems = dict[str, str]


@contextmanager
def _run(
    program: BotProgram, launcher: Launcher, limits: Limits
) -> Generator[tuple[Supervisor, Bot]]:
    supervisor = make_supervisor([program], launcher, limits)
    try:
        [bot] = supervisor.start()
        yield supervisor, bot
    finally:
        _ = supervisor.stop(0)


def _fact(supervisor: Supervisor, bot: Bot, wanted: FactKind, seconds: float) -> Fact:
    until = supervisor.now() + int(seconds * 10**9)
    while True:
        seen = supervisor.changes()
        found = bot.poll(until)
        if found is not None:
            if found.kind in ("not_started", "supervisor_failed"):
                raise OSError(found.detail)
            if found.kind == wanted or found.kind not in ("reply", "too_long"):
                return found
            continue
        if supervisor.now() >= until:
            return Fact("timeout", until, detail="the fence took too long")
        supervisor.wait(seen, until)


def _log(bot: Bot) -> str:
    return bot.take_log().decode(errors="replace").strip()[-500:]


def _reply(supervisor: Supervisor, bot: Bot, seconds: float) -> bytes:
    found = _fact(supervisor, bot, "reply", seconds)
    if found.kind == "reply":
        return found.line
    raise OSError(_log(bot) or found.detail or "the fence gave no answer")


@final
class _Trial:
    def __init__(self, launcher: Launcher, variables: Iterable[str], folder: Path) -> None:
        self._launcher = launcher
        self._variables = {*variables, "PWD", "LC_CTYPE"}
        self._folder = folder / "bot"
        self._folder.mkdir()
        _ = shutil.copy(Path(__file__).with_name("probe.py"), self._folder)
        self._secret = folder / "secret"
        _ = self._secret.write_text("a seed")

    def _program(self, attempt: str, told: object = None) -> BotProgram:
        command = ("python", "probe.py", attempt, json.dumps(told))
        return BotProgram(command=command, folder=self._folder)

    def _ask(self, attempt: str, told: object) -> _Answer:
        with _run(self._program(attempt, told), self._launcher, _LIMITS) as (supervisor, bot):
            return cast("_Answer", json.loads(_reply(supervisor, bot, _SECONDS)))

    # Each of these returns the protections that do not hold.

    def look(self) -> _Problems:
        name = f"ergodiac-{secrets.token_hex(8)}"
        column = ("x86_64", "aarch64").index(machine())
        paths = [self._secret, Path.home(), "/etc/passwd", "/proc", "/sys", "/run", "/home"]
        with (
            socket.create_server(("127.0.0.1", 0)) as server,
            socket.socket(socket.AF_UNIX) as unix,
        ):
            unix.bind("\0" + name)
            unix.listen()
            answer = self._ask(
                "look",
                Told(
                    paths=[str(path) for path in paths],
                    runner=os.getpid(),
                    calls={call: numbers[column] for call, numbers in CALLS.items()},
                    port=cast("tuple[str, int]", server.getsockname())[1],
                    name=name,
                ),
            )
        extra = {*cast("list[str]", answer["environment"])} - self._variables
        checks: dict[str, tuple[tuple[str, object], ...]] = {
            "files_hidden": (
                ("it could read", answer["read"]),
                ("it could change its own files", answer["written"]),
                ("it had open files", answer["open"]),
            ),
            "runner_hidden": (
                ("it could see the runner", answer["runner"]),
                ("it could use", answer["calls"]),
                ("it could see the settings", sorted(extra)),
            ),
            "no_network": (
                ("it could connect to", answer["network"]),
                ("it could open sockets of the kinds", answer["sockets"]),
            ),
            "own_core": (
                ("it had more than one core", answer["cores"] != 1),
                ("it could move to another core", answer["moved"]),
            ),
        }
        return {
            protection: "; ".join(
                what if value is True else f"{what} {value}" for what, value in found if value
            )
            for protection, found in checks.items()
            if any(value for _, value in found)
        }

    def eat(self) -> _Problems:
        with _run(self._program("eat", 2 * _MEMORY), self._launcher, _LIMITS) as (supervisor, bot):
            found = _fact(supervisor, bot, "limit_exceeded", _SECONDS)
            if found.kind == "limit_exceeded":
                return {}
            return {"memory": f"the limit on memory did not hold. {_log(bot)}".strip()}

    def fork(self) -> _Problems:
        answer = self._ask("fork", _PROCESSES + 5)
        # The probe counts as well.
        if answer["started"] == _PROCESSES - 1:
            return {}
        return {"processes": f"the limit on processes did not hold: {answer}"}

    def leave(self) -> _Problems:
        with _run(self._program("leave"), self._launcher, _LIMITS) as (supervisor, bot):
            found = _fact(supervisor, bot, "exited", _SECONDS)
            if found.kind != "exited":
                raise OSError(_log(bot) or found.detail or "the probe did not exit")
            return {} if _soon(lambda: bot.cpu_ns is None) else {"children_end": "one stayed"}

    def stay(self) -> _Problems:
        """Kill a runner as soon as its bot is ready, then look for its control group."""
        program = self._program("stay")
        plan = self._launcher.plan(program, _LIMITS, 0)
        if plan.group is None:
            raise OSError("the fence needs a control group")
        group = Path(plan.group)
        try:
            _kill_runner(pickle.dumps((plan, program, _LIMITS, _SECONDS)), group)
            if _soon(lambda: not group.exists()):
                return {}
            return {"ends_with_runner": "a bot went on without its runner"}
        finally:
            # A runner that failed before saying it was ready may also have left a bot.
            with suppress(FileNotFoundError):
                _ = (group / "cgroup.kill").write_bytes(b"1")


@final
class _Planned:
    """Give the runner the plan that was made for it."""

    name = "fence"
    cores = 1
    protections = Protections()

    def __init__(self, plan: Plan) -> None:
        self._plan = plan

    def plan(self, program: BotProgram, limits: Limits, seat: int) -> Plan:
        del program, limits, seat
        return self._plan

    def started(self, bot: Endable | None) -> None:
        del bot


def _runner() -> None:
    plan, program, limits, seconds = cast(
        "tuple[Plan, BotProgram, Limits, float]",
        pickle.load(sys.stdin.buffer),  # noqa: S301  # reason: the plan comes from our own parent process
    )
    with _run(program, _Planned(plan), limits) as (supervisor, bot):
        _ = _reply(supervisor, bot, seconds)
        _ = sys.stdout.buffer.write(b"ready\n")
        _ = sys.stdout.buffer.flush()
        _ = sys.stdin.buffer.read()


def _kill_runner(data: bytes, group: Path) -> None:
    name = _runner.__name__
    code = f"from ergodiac.engine.supervisor.trial import {name}; {name}()"
    path = os.pathsep.join(str(Path(entry).absolute()) for entry in sys.path)
    sender, reader = socket.socketpair()
    with sender, reader, TemporaryFile() as log:
        runner = subprocess.Popen(  # noqa: S603  # reason: it runs this module in the same Python
            [sys.executable, "-c", code],
            stdin=reader.fileno(),
            stdout=subprocess.PIPE,
            stderr=log,
            # Use the same packages and supervisor setting as the other trials.
            env={**os.environ, "PYTHONPATH": path},
        )
        reader.close()
        until = time.monotonic() + _SECONDS
        ready = False
        with cast("IO[bytes]", runner.stdout) as output, DefaultSelector() as selector:
            try:
                _ = selector.register(output, EVENT_READ)
                sender.settimeout(_SECONDS)
                with suppress(OSError):  # A runner that stopped early may have written a reason.
                    sender.sendall(data)
                    readable = selector.select(max(0, until - time.monotonic()))
                    ready = bool(readable) and os.read(output.fileno(), 6) == b"ready\n"
                if ready and not group.exists():
                    raise OSError("the bot's control group is missing while it is running")
            finally:
                runner.kill()
                _ = runner.wait(timeout=_SECONDS)
        if not ready:
            _ = log.seek(0)
            raise OSError(log.read().decode(errors="replace").strip() or "the runner was not ready")


def _soon(condition: Callable[[], bool]) -> bool:
    until = time.monotonic() + _SECONDS
    while not (holds := condition()) and time.monotonic() < until:
        time.sleep(0.01)
    return holds


def try_out(launcher: Launcher, variables: Iterable[str]) -> dict[str, str]:
    """Start programs that try to get out of the fence.

    Args:
        launcher: Plans how to start a bot behind the fence.
        variables: The names in the environment that a bot is meant to have.

    Returns:
        The names of the protections that do not hold, each with the reason.
    """
    everything = Protections().missing()
    with TemporaryDirectory(prefix="ergodiac-") as folder:
        trial = _Trial(launcher, variables, Path(folder))
        attempts = (trial.look, trial.eat, trial.fork, trial.leave, trial.stay)
        problems: _Problems = {}
        with ThreadPoolExecutor(len(attempts)) as pool:
            for work in [pool.submit(attempt) for attempt in attempts]:
                try:
                    problems |= work.result()
                except (OSError, ValueError, subprocess.SubprocessError) as error:
                    # If one attempt fails for a reason of its own, nothing can be trusted.
                    return dict.fromkeys(everything, str(error))
    return problems
