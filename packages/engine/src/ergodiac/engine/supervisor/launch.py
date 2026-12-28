"""Starting a program, with the protection that a system offers."""

import errno
import os
import shutil
import signal
import subprocess
import sys
from collections.abc import Generator, Mapping
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Protocol, cast, final

from ergodiac.engine.supervisor.plan import Plan

__all__ = [
    "PYTHON_NAMES",
    "BotProgram",
    "Endable",
    "Launcher",
    "Limits",
    "PlainLauncher",
    "Protections",
    "environment",
    "find_program",
    "is_own_fault",
    "one_thread",
    "spawn",
    "start_plain",
]

PYTHON_NAMES = ("python", "python3")
"""A command that starts with one of these uses the Python that runs the match, on every system."""

# Numeric libraries start one thread for each core unless they are told not to.
_ONE_THREAD = (
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
    "NUMEXPR_NUM_THREADS",
)
# Without these two, many programs on Windows fail.
_PASSED_ON = ("PATH", "SystemRoot", "SystemDrive")

# Errors that the bot's own command or files cause. After any other, the machine is to blame.
_OWN_FAULTS = frozenset(
    {
        errno.ENOENT,
        errno.EACCES,
        errno.EPERM,
        errno.ENOEXEC,
        errno.ENOTDIR,
        errno.EISDIR,
        errno.ELOOP,
        errno.ENAMETOOLONG,
        errno.E2BIG,
    }
)


@final
@dataclass(frozen=True, slots=True)
class BotProgram:
    """How to start a bot.

    Attributes:
        command: The program and its arguments, such as `("python", "bot.py")`. The name `python`
            means the Python that runs the match. A path is relative to the folder.
        folder: The bot's own folder, in which it runs.
        packages: A folder of packages that it may import, besides what comes with Python.
    """

    command: tuple[str, ...]
    folder: Path
    packages: Path | None = None


@final
@dataclass(frozen=True, slots=True)
class Limits:
    """What each bot may use, together with its children. None means no limit.

    Attributes:
        memory_bytes: The most memory.
        processes: The most processes and threads.
    """

    memory_bytes: int | None = None
    processes: int | None = None


@final
@dataclass(frozen=True, slots=True)
class Protections:
    """What holds in a match. The meaning of each is in `specs/supervisor/README.md`.

    Attributes:
        children_end: All children of a bot end with it.
        ends_with_runner: The bots end if the runner is killed.
        memory: The limit on memory.
        processes: The limit on processes.
        runner_hidden: A bot cannot read the runner's memory, which holds the seed.
        files_hidden: A bot cannot read other files, such as the replay or another bot.
        no_network: A bot has no network.
        own_core: Each bot has a processor core of its own.
    """

    children_end: bool = False
    ends_with_runner: bool = False
    memory: bool = False
    processes: bool = False
    runner_hidden: bool = False
    files_hidden: bool = False
    no_network: bool = False
    own_core: bool = False

    def missing(self) -> list[str]:
        """Return the names of those that do not hold."""
        holds = cast("dict[str, bool]", asdict(self))
        return [name for name, value in holds.items() if not value]


class Endable(Protocol):
    """A bot that can be ended by force."""

    def end(self) -> None:
        """End the program and its children, also if it is paused or has ended."""
        ...


class Launched(Endable, Protocol):
    """A program that was started. Everything here can be called from any thread, and repeated."""

    @property
    def process(self) -> subprocess.Popen[bytes]:
        """The process. Its input, output and standard error are pipes."""
        ...

    def pause(self) -> None:
        """Stop the program and its children until `resume`."""
        ...

    def resume(self) -> None:
        """Let them go on."""
        ...

    def not_started(self, log: bytes) -> tuple[str, bool] | None:
        """Say after the end why the bot itself never ran, if something around it failed.

        Args:
            log: What was written to standard error.

        Returns:
            None if the bot ran, or the reason, and whether the bot's own command is the cause.
        """
        ...

    def broken_limit(self) -> str | None:
        """Say which limit ended the program, if the system reports it. Call it after the end."""
        ...

    def cpu_ns(self) -> int | None:
        """The processor time that was used, or None if the system does not say."""
        ...

    def close(self) -> None:
        """Give back what the system holds for the program, after the end."""
        ...


class Launcher(Protocol):
    """Plans how to start bots, with a certain protection."""

    @property
    def name(self) -> str:
        """A short name, for the replay."""
        ...

    @property
    def cores(self) -> int:
        """How many bots of a match get a processor core of their own."""
        ...

    @property
    def protections(self) -> Protections:
        """What holds, from a test and not from the name of the system.

        A limit holds only if one is set, and there must be a core for every bot.
        """
        ...

    def plan(self, program: BotProgram, limits: Limits, seat: int) -> Plan:
        """Plan how to start a bot.

        Args:
            program: The bot.
            limits: What it may use.
            seat: Its player number, from 0.

        Returns:
            The plan for the starter.

        Raises:
            OSError: If it cannot be started. `is_own_fault` says who is to blame.
        """
        ...

    def started(self, bot: Endable | None) -> None:
        """Hear about a start after the bot is ready to be stopped.

        Args:
            bot: The bot, or None if the program did not start.
        """
        ...


def _python() -> str:
    """Find the program that is Python itself.

    In a virtual environment on Windows, `python.exe` only starts another program, which is the real
    one. A bot that is paused would then go on.
    """
    if sys.platform == "win32":
        return cast("str", getattr(sys, "_base_executable", sys.executable))
    return sys.executable


def is_own_fault(error: OSError) -> bool:
    """Say whether a bot's own command or files caused an error at the start."""
    return error.errno in _OWN_FAULTS


def environment(
    runner: Mapping[str, str] = os.environ, packages: Path | None = None
) -> dict[str, str]:
    """Make the environment of a bot. It holds nothing private, such as a token of the runner."""
    kept = {name: runner[name] for name in _PASSED_ON if name in runner}
    if sys.platform == "win32" and _python() != sys.executable:
        # This way it still finds the packages of the environment. `multiprocessing` does the same.
        kept["__PYVENV_LAUNCHER__"] = sys.executable
    if packages is not None:
        kept["PYTHONPATH"] = str(packages)
    return kept | one_thread()


def one_thread() -> dict[str, str]:
    """Return the settings that keep numeric libraries to one thread."""
    return dict.fromkeys(_ONE_THREAD, "1")


def find_program(program: BotProgram, path: str | None) -> list[str]:
    """Find the program itself, so that a missing one is noticed on every system."""
    first, *rest = program.command
    if first in PYTHON_NAMES:
        return [_python(), *rest]
    if Path(first).name != first:
        # A name with a folder in it, such as `./bot`, is relative to the bot's folder.
        first = str(program.folder.absolute() / first)
    found = shutil.which(first, path=path)
    if found is None and not Path(first).is_file():
        raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), first)
    return [found or first, *rest]  # A file that is not a program fails when it is started.


@final
class _Plain:
    """A program in a process group of its own, on Linux or macOS."""

    def __init__(self, process: subprocess.Popen[bytes]) -> None:
        self.process: subprocess.Popen[bytes] = process
        self._closed = False

    def _signal(self, number: int) -> None:
        if self._closed or sys.platform == "win32":
            return
        # Perhaps nobody is left in the group. macOS then says that it is not permitted.
        with suppress(ProcessLookupError, PermissionError):
            os.killpg(self.process.pid, number)

    def pause(self) -> None:
        if sys.platform != "win32":
            self._signal(signal.SIGSTOP)

    def resume(self) -> None:
        if sys.platform != "win32":
            self._signal(signal.SIGCONT)

    def end(self) -> None:
        if sys.platform == "win32":
            self.process.kill()
        else:
            # Once the program is gone and its children are ended, nobody is left in the group. The
            # system may then give its number to a program that is not a bot, so this is the last
            # signal to it.
            last = self.process.returncode is not None
            self._signal(signal.SIGKILL)
            self._closed = self._closed or last

    def not_started(self, log: bytes) -> tuple[str, bool] | None:
        del log  # A program that cannot be started is noticed at once.

    def broken_limit(self) -> str | None:
        return None

    def cpu_ns(self) -> int | None:
        return None

    def close(self) -> None:
        self._closed = True


@final
class PlainLauncher:
    """Plans to start bots as ordinary programs, with little protection.

    A bot can read the user's files and the memory of the runner, with the seed in it. This is for
    one's own bots on one's own computer.
    """

    name: str = "plain"
    cores: int = 0

    @property
    def protections(self) -> Protections:
        """What holds: nothing that every bot has to respect."""
        return Protections()

    def plan(self, program: BotProgram, limits: Limits, seat: int) -> Plan:
        """Plan a start. See `Launcher`."""
        del seat
        variables = environment(packages=program.packages)
        # Keep the bot in the runner's session, so it is ended if it is paused when the runner dies.
        return Plan(
            command=tuple(find_program(program, variables.get("PATH"))),
            folder=str(program.folder),
            environment=variables,
            memory_bytes=limits.memory_bytes if sys.platform == "linux" else None,
        )

    def started(self, bot: Endable | None) -> None:
        """Leave the started bot to the supervisor."""
        del bot


def _file_of(data: bytes, keeping: ExitStack) -> int:
    """Keep a file without a name open until the program has it."""
    if sys.platform != "linux":
        message = "the fence needs Linux"
        raise OSError(message)
    file = keeping.enter_context(os.fdopen(os.memfd_create("ergodiac"), "w+b"))
    _ = file.write(data)
    _ = file.seek(0)
    return file.fileno()


@contextmanager
def spawn(plan: Plan) -> Generator[tuple[subprocess.Popen[bytes], int]]:
    """Start the program and hand it over, with the reading end of its status pipe, if any."""
    command = list(plan.command)
    given: list[int] = []
    status = -1
    with ExitStack() as reading, ExitStack() as giving:
        for option, data in plan.files:
            number = _file_of(data, giving)
            given.append(number)
            command.extend((option, str(number)))
        if plan.status is not None:
            status, writing = os.pipe()
            _ = reading.callback(os.close, status)
            _ = giving.callback(os.close, writing)
            os.set_blocking(status, False)  # reason: it takes no name
            given.append(writing)
            command.extend((plan.status, str(writing)))
        process = subprocess.Popen(  # noqa: S603  # reason: running the bot's own program is the purpose
            [*command, *plan.arguments],
            cwd=plan.folder,
            env=plan.environment,
            bufsize=0,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            pass_fds=given,
            start_new_session=plan.own_session,
            process_group=None if plan.own_session else 0,
        )
        try:
            giving.close()
            yield process, status
        except BaseException:
            with process:
                _Plain(process).end()
            raise
        if plan.group is not None:
            _ = reading.pop_all()


def start_plain(plan: Plan) -> Launched:
    """Start a bot in an ordinary process group."""
    with spawn(plan) as (process, _):
        if plan.memory_bytes is not None:
            _limit_memory(process.pid, plan.memory_bytes)
        return _Plain(process)


def _limit_memory(pid: int, size: int) -> None:
    """Limit the memory of a process and of each child that it starts, one by one."""
    if sys.platform == "linux":
        import resource  # noqa: PLC0415  # reason: other systems do not have it

        with suppress(ProcessLookupError):  # It has already ended, which will be reported.
            _ = resource.prlimit(pid, resource.RLIMIT_AS, (size, size))
