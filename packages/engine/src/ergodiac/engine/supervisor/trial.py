"""Finds out whether the fence holds, by trying to get out of it."""

import json
import os
import secrets
import shutil
import socket
import subprocess
import threading
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from platform import machine
from tempfile import TemporaryDirectory
from typing import IO, cast, final

from ergodiac.engine.supervisor.launch import BotProgram, Launched, Limits, Protections
from ergodiac.engine.supervisor.probe import Told
from ergodiac.engine.supervisor.seccomp import CALLS

__all__ = ["try_out"]

_SECONDS = 10
_MEMORY = 200 << 20
_PROCESSES = 8
_LIMITS = Limits(memory_bytes=_MEMORY, processes=_PROCESSES)

type _Answer = dict[str, object]
type _Launch = Callable[[BotProgram, Limits, int], Launched]
type _Problems = dict[str, str]


def _close(launched: Launched) -> None:
    launched.end()
    process = launched.process
    for pipe in (process.stdin, process.stdout, process.stderr):
        if pipe is not None:
            pipe.close()
    _ = process.wait()
    launched.close()


@final
class _Trial:
    def __init__(self, launch: _Launch, variables: Iterable[str], folder: Path) -> None:
        self._launch = launch
        self._variables = {*variables, "PWD", "LC_CTYPE"}
        self._folder = folder / "bot"
        self._folder.mkdir()
        _ = shutil.copy(Path(__file__).with_name("probe.py"), self._folder)
        self._secret = folder / "secret"
        _ = self._secret.write_text("a seed")

    def _start(self, attempt: str, told: object = None) -> Launched:
        command = ("python", "probe.py", attempt, json.dumps(told))
        return self._launch(BotProgram(command=command, folder=self._folder), _LIMITS, 0)

    def _ask(self, attempt: str, told: object = None) -> tuple[_Answer | None, str | None, str]:
        """Return the probe's answer, the limit that it broke, and its complaints."""
        launched = self._start(attempt, told)
        try:
            output, log = launched.process.communicate(timeout=_SECONDS)
            launched.end()
            limit = launched.broken_limit()
        finally:
            _close(launched)
        answer = cast("_Answer", json.loads(output)) if output.strip() else None
        return answer, limit, log.decode(errors="replace").strip()[-500:]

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
            answer, _, log = self._ask(
                "look",
                Told(
                    paths=[str(path) for path in paths],
                    runner=os.getpid(),
                    calls={call: numbers[column] for call, numbers in CALLS.items()},
                    port=cast("tuple[str, int]", server.getsockname())[1],
                    name=name,
                ),
            )
        if answer is None:
            raise OSError(log or "the fence gave no answer")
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
        _, limit, log = self._ask("eat", 2 * _MEMORY)
        return {} if limit else {"memory": f"the limit on memory did not hold. {log}"}

    def fork(self) -> _Problems:
        answer, _, log = self._ask("fork", _PROCESSES + 5)
        # The probe counts as well.
        if answer is not None and answer["started"] == _PROCESSES - 1:
            return {}
        return {"processes": f"the limit on processes did not hold: {answer} {log}".strip()}

    def leave(self) -> _Problems:
        launched = self._start("leave")
        try:
            _ = launched.process.wait(_SECONDS)
            launched.end()
            return (
                {} if _soon(lambda: launched.cpu_ns() is None) else {"children_end": "one stayed"}
            )
        finally:
            _close(launched)

    def stay(self) -> _Problems:
        """End the thread that started a bot, which is the same as if the runner were killed."""
        started: list[Launched] = []

        def start() -> None:
            try:
                launched = self._start("stay")
            except OSError:
                return
            started.append(launched)
            # When the bot has written something, the fence is complete.
            _ = cast("IO[bytes]", launched.process.stdout).readline()

        thread = threading.Thread(target=start)
        thread.start()
        thread.join()
        if not started:
            return {}  # Every other attempt says why.
        [launched] = started
        try:
            _ = launched.process.wait(_SECONDS)
        except subprocess.TimeoutExpired:
            pass
        else:
            # Outside is only a process of `bwrap`. Those inside must be gone as well.
            if _soon(lambda: launched.cpu_ns() is None):
                return {}
        finally:
            _close(launched)
        return {"ends_with_runner": "a bot went on without its runner"}


def _soon(condition: Callable[[], bool]) -> bool:
    until = time.monotonic() + _SECONDS
    while not (holds := condition()) and time.monotonic() < until:
        time.sleep(0.01)
    return holds


def try_out(launch: _Launch, variables: Iterable[str]) -> dict[str, str]:
    """Start programs that try to get out of the fence.

    Args:
        launch: Starts a bot behind the fence.
        variables: The names in the environment that a bot is meant to have.

    Returns:
        The names of the protections that do not hold, each with the reason.
    """
    everything = Protections().missing()
    with TemporaryDirectory(prefix="ergodiac-") as folder:
        trial = _Trial(launch, variables, Path(folder))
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
