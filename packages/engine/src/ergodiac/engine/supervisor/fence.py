"""The fence on Linux: a bot sees its own folder and its language, and nothing else of the computer.

`bwrap` hides the files, the other processes and the network. A scope of the user's `systemd` counts
the memory and the processes. The whole family can be paused and ended at once through it. The rules
are in `specs/supervisor/README.md`.
"""

import os
import posixpath
import secrets
import subprocess
import sys
import threading
import time
from collections.abc import Iterable, Mapping, Sequence
from contextlib import suppress
from functools import cached_property
from pathlib import Path
from typing import Final, final

from ergodiac.engine.supervisor.launch import (
    PYTHON_NAMES,
    BotProgram,
    Launched,
    Limits,
    Protections,
    one_thread,
)
from ergodiac.engine.supervisor.seccomp import make_filter
from ergodiac.engine.supervisor.trial import try_out

__all__ = ["Fence", "FenceError", "python_folders"]

_GROUPS: Final = Path("/sys/fs/cgroup")
_PROCESSORS: Final = Path("/sys/devices/system/cpu")
_SLICE = "app.slice"
_BOT, _PYTHON, _PACKAGES = "/bot", "/python", "/packages"
_TEMPORARY_BYTES = 16 << 20
_NOBODY = "65534"
# What a Python that brings its own libraries still needs from the system. The last two are for the
# newest versions and for numeric packages.
_LIBRARIES = (
    *("libc.so.6", "libm.so.6", "libdl.so.2", "libpthread.so.0", "librt.so.1", "libutil.so.1"),
    *("libgcc_s.so.1", "libstdc++.so.6"),
)
_LOADERS = ("/lib64/ld-linux-x86-64.so.2", "/lib/ld-linux-aarch64.so.1")
_DEVICES = ("/dev/null", "/dev/zero", "/dev/random", "/dev/urandom")
_VARIABLES: Final = one_thread() | {
    "PATH": f"{_PYTHON}/bin:/usr/bin",
    "HOME": "/tmp",  # noqa: S108  # reason: the bot has a private one
    "LANG": "C.UTF-8",
}

# How many files a bot may have open. This is the usual value, but some runners have 524,288.
# - A Python that knows no better way closes that many numbers, one by one, for each program that it
#   starts. That took 0.8 s, from the time that a bot has to think.
# - A bot can send open files to itself and leave them on the way. The system counts them for the
#   whole user, and lets nobody send more who may have fewer open. `systemd-run` must send one to
#   start a bot, so it gets the highest limit there is, and no bot can raise its own.
_OPEN_FILES = 1024

# How long systemd may take to say why a scope ended. It was up to 0.8 s when a limit was broken.
_PATIENCE = 3.0


class FenceError(OSError):
    """The fence cannot be used on this computer."""


def _runner_environment() -> dict[str, str]:
    """What the tools around the bot need. The bot does not see it."""
    user = os.getuid() if sys.platform != "win32" else 0
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "XDG_RUNTIME_DIR": os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{user}"),
    }


def _systemctl(*arguments: str) -> str:
    try:
        done = subprocess.run(  # noqa: S603  # reason: a fixed command, with names made here
            ["systemctl", "--user", *arguments],  # noqa: S607  # reason: its place differs
            env=_runner_environment(),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        message = f"the user's systemd does not answer: {error}"
        raise FenceError(message) from None
    if done.returncode:
        message = f"the user's systemd does not answer: {done.stderr.decode(errors='replace')}"
        raise FenceError(message.strip())
    return done.stdout.decode(errors="replace")


def python_folders() -> dict[str, Path]:
    """Find what the Python that runs this needs, by the place where a bot sees it."""
    prefix = Path(sys.base_prefix).resolve()
    if prefix == Path("/usr"):
        return {"/usr": prefix}  # The system's own Python uses libraries from all over it.
    shown = {_PYTHON: prefix}
    for name in _LOADERS:
        if Path(name).exists():
            shown[name] = Path(name).resolve()
            folder = shown[name].parent
            # On some systems the loader is not next to the libraries.
            places = [folder, *sorted(Path("/usr/lib").glob("*-linux-gnu")), Path("/usr/lib64")]
            home = next((place for place in places if (place / "libc.so.6").exists()), folder)
            shown |= {str(home / lib): home / lib for lib in _LIBRARIES if (home / lib).exists()}
    return shown


def _covers_packages(place: str) -> bool:
    """Say whether something shown there would hide or change the packages of the event."""
    parts = posixpath.normpath("/" + place.lstrip("/")).split("/")
    return parts[1] in {"", _PACKAGES.strip("/")}


def _core_of(number: int) -> str:
    """Say which core a number belongs to. Two threads of one core share it."""
    file = _PROCESSORS / f"cpu{number}/topology/thread_siblings_list"
    return file.read_text().strip() if file.exists() else str(number)


def _physical_cores(numbers: Iterable[int]) -> list[int]:
    """Keep one number for each core, in the same order."""
    found: dict[str, int] = {}
    for number in numbers:
        _ = found.setdefault(_core_of(number), number)
    return list(found.values())


def _own_cores() -> list[int]:
    return sorted(os.sched_getaffinity(0)) if sys.platform == "linux" else []


def _limit_files(soft: int, hard: int) -> tuple[str, str]:
    return "prlimit", f"--nofile={soft}:{hard}"


def _file_of(data: bytes) -> int:
    """Put data into a file without a name, and return its open number."""
    if sys.platform != "linux":
        message = "the fence needs Linux"
        raise FenceError(message)
    number = os.memfd_create("ergodiac")
    _ = os.write(number, data)
    _ = os.lseek(number, 0, os.SEEK_SET)
    return number


@final
class _Fenced:
    """A bot behind the fence."""

    def __init__(self, process: subprocess.Popen[bytes], group: Path, status: int) -> None:
        # Writing to another group could stop or kill programs that are not ours.
        if not (group.name.startswith("ergodiac-") and group.name.endswith(".scope")):
            message = f"{group.name} is not the group of a bot"
            raise ValueError(message)
        self.process: subprocess.Popen[bytes] = process
        self._group = group
        self._status = status
        self._forced = False
        self._failed = False
        self._freezer: int | None = None
        self._closed = False
        self._lock = threading.Lock()

    def _freeze(self, value: bytes) -> None:
        # The file stays open, as a bot is paused after each of its moves. The group goes when the
        # last program ends, and the open file then leads to nothing.
        with self._lock, suppress(OSError):
            if self._closed:
                return
            if self._freezer is None:
                self._freezer = os.open(self._group / "cgroup.freeze", os.O_WRONLY)
            _ = os.pwrite(self._freezer, value, 0)

    def pause(self) -> None:
        self._freeze(b"1")

    def resume(self) -> None:
        self._freeze(b"0")

    def end(self) -> None:
        if self.process.poll() is None:
            self._forced = True
            self.process.kill()
        with suppress(OSError):  # The group goes when the last program ends.
            number = os.open(self._group / "cgroup.kill", os.O_WRONLY)
            try:
                _ = os.write(number, b"1")
            finally:
                os.close(number)

    def broken_limit(self) -> str | None:
        until = time.monotonic() + _PATIENCE
        while time.monotonic() < until:
            answer = _systemctl("show", self._group.name, "-p", "ActiveState", "-p", "Result")
            facts = dict(line.split("=", 1) for line in answer.splitlines() if "=" in line)
            self._failed = facts.get("ActiveState") == "failed"
            if facts.get("Result") == "oom-kill":
                return "it used too much memory"
            if self._failed or facts.get("ActiveState") == "inactive":
                return None
            time.sleep(0.01)
        return None

    def not_started(self, log: bytes) -> tuple[str, bool] | None:
        # `bwrap` writes how the program ended only if the program was there and ran.
        if self._forced or b'"exit-code"' in self._read_status():
            return None
        detail = log[:300].decode(errors="replace").strip()
        return detail or "the fence ended", log.startswith(b"bwrap: execvp ")

    def _read_status(self) -> bytes:
        found = b""
        with suppress(BlockingIOError):
            while chunk := os.read(self._status, 4096):
                found += chunk
        return found

    def cpu_ns(self) -> int | None:
        with suppress(OSError):
            for line in (self._group / "cpu.stat").read_text().splitlines():
                name, _, value = line.partition(" ")
                if name == "usage_usec":
                    return int(value) * 1000
        return None

    def close(self) -> None:
        with self._lock:
            self._closed = True
            if self._freezer is not None:
                os.close(self._freezer)
                self._freezer = None
        if self._status >= 0:
            os.close(self._status)
            self._status = -1
        if self._failed:
            self._failed = False
            with suppress(FenceError):  # Then the user's systemd remembers it, which is harmless.
                _ = _systemctl("reset-failed", self._group.name)


@final
class Fence:
    """Starts bots behind a fence. This needs Linux with `bwrap` and a user's `systemd`.

    Before it says what holds, it starts a program that tries to get out. That takes about a second,
    once for each object.
    """

    name: str = "fence"

    def __init__(
        self, *, shown: Mapping[str, Path] | None = None, cores: Sequence[int] | None = None
    ) -> None:
        """Prepare the fence.

        Args:
            shown: More files and folders that every bot may read, by the place where it sees them.
            cores: The processor cores for the bots, by seat. The usual value is every core that
                this program may use. Matches that run at once need different ones. Of two numbers
                that are threads of one core, only the first is used.

        Raises:
            ValueError: If `shown` uses the place of the packages, which the replay names.
        """
        for place in shown or {}:
            if _covers_packages(place):
                message = f"{place!a} is the place of the packages. Name them in the match request"
                raise ValueError(message)
        self._shown = python_folders() | dict(shown or {})
        self._cores = _physical_cores(_own_cores() if cores is None else cores)
        self._filter = make_filter()

    @property
    def cores(self) -> int:
        """How many bots get a core of their own."""
        return len(self._cores)

    @cached_property
    def problems(self) -> dict[str, str]:
        """Which protections do not hold, each with the reason."""
        self._sweep()
        return try_out(self.launch, _VARIABLES)

    @property
    def protections(self) -> Protections:
        """What holds, as the program that tried to get out found it."""
        return Protections(
            **{name: name not in self.problems for name in Protections.__dataclass_fields__}
        )

    @cached_property
    def _slice(self) -> Path:
        group = _systemctl("show", "-p", "ControlGroup", "--value").strip()
        if not group.startswith("/"):
            message = "the user's systemd does not say which group it uses"
            raise FenceError(message)
        return _GROUPS / group.strip("/") / _SLICE

    def _options(self, folder: Path) -> Iterable[str]:
        names = ("user", "pid", "ipc", "uts", "cgroup", "net")
        yield from (f"--unshare-{name}" for name in names)
        # Never use `--as-pid-1`. The system would then be asked to end the bot itself with the
        # runner, and a bot can take that back. Without it, the first process inside is one of
        # `bwrap`. The bot cannot touch it, and everything inside ends with it.
        yield from ("--disable-userns", "--die-with-parent", "--new-session")
        yield from ("--uid", _NOBODY, "--gid", _NOBODY, "--hostname", "bot", "--cap-drop", "ALL")
        yield "--clearenv"
        for name, value in _VARIABLES.items():
            yield from ("--setenv", name, value)
        for inside, outside in self._shown.items():
            yield from ("--ro-bind", str(outside), inside)
        if "/usr" in self._shown:
            for name in ("bin", "lib", "lib64"):
                yield from ("--symlink", f"usr/{name}", f"/{name}")
        for device in _DEVICES:
            yield from ("--dev-bind", device, device)
        yield from ("--ro-bind", str(folder), _BOT, "--chdir", _BOT)
        yield from ("--size", str(_TEMPORARY_BYTES), "--tmpfs", "/tmp", "--remount-ro", "/")  # noqa: S108  # reason: the bot's own

    def _command(self, program: BotProgram) -> list[str]:
        first, *rest = program.command
        if first in PYTHON_NAMES:
            home = "/usr" if "/usr" in self._shown and _PYTHON not in self._shown else _PYTHON
            first = f"{home}/bin/python{sys.version_info[0]}.{sys.version_info[1]}"
        return [first, *rest]

    def launch(self, program: BotProgram, limits: Limits, seat: int) -> Launched:
        """Start a bot. See `Launcher`."""
        if not program.folder.is_dir():
            raise NotADirectoryError(20, os.strerror(20), str(program.folder))
        unit = f"ergodiac-{os.getpid()}-{secrets.token_hex(8)}.scope"
        group = self._slice / unit
        bounds = ["MemorySwapMax=0"]
        if limits.memory_bytes is not None:
            bounds.append(f"MemoryMax={limits.memory_bytes}")
        if limits.processes is not None:
            # Two more, for the processes of `bwrap` that wait outside and inside.
            bounds.append(f"TasksMax={limits.processes + 2}")
        core = ["taskset", "-c", str(self._cores[seat % len(self._cores)])] if self._cores else []
        now, most = _open_files()
        fewer = min(now, _OPEN_FILES)
        status, writes_status = os.pipe()
        os.set_blocking(status, False)  # reason: it takes no name
        given = [writes_status]
        # The order matters: `_options` empties the environment, and ends by closing the root.
        shown = named = ()
        if program.packages is not None:
            shown = ("--ro-bind", str(program.packages), _PACKAGES)
            named = ("--setenv", "PYTHONPATH", _PACKAGES)
        try:
            given.append(_file_of(self._filter))
            options = [
                *shown,
                *self._options(program.folder.absolute()),
                *named,
                *("--json-status-fd", str(given[0]), "--seccomp", str(given[1])),
            ]
            given.append(_file_of(b"".join(os.fsencode(option) + b"\0" for option in options)))
            process = subprocess.Popen(  # noqa: S603  # reason: running the bot's own program is the purpose
                [
                    *core,
                    *_limit_files(most, most),
                    *("systemd-run", "--user", "--scope", "--quiet"),
                    *(f"--unit={unit}", f"--slice={_SLICE}"),
                    *(word for bound in bounds for word in ("-p", bound)),
                    *("--", *_limit_files(fewer, fewer)),
                    *("bwrap", "--args", str(given[2]), "--", *self._command(program)),
                ],
                cwd="/",
                env=_runner_environment(),
                bufsize=0,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                pass_fds=given,
                start_new_session=True,
            )
        except FileNotFoundError as error:
            os.close(status)
            message = f"the fence needs a program that is not installed: {error}"
            raise FenceError(message) from None
        except BaseException:
            os.close(status)
            raise
        finally:
            for number in given:
                os.close(number)
        _save_no_memory(process.pid)
        return _Fenced(process, group, status)

    def _sweep(self) -> None:
        """Remove what is left of runners that were killed."""
        with suppress(FenceError):
            units = _systemctl(
                "list-units", "ergodiac-*.scope", "--all", "--plain", "--no-legend", "--full"
            )
            for line in units.splitlines():
                unit = line.split()[0]
                runner = unit.split("-")[1]
                if runner.isdigit() and not _is_running(int(runner)):
                    _ = _systemctl("kill", "--signal=KILL", unit) if " running " in line else None
                    _ = _systemctl("reset-failed", unit) if " failed " in line else None


def _is_running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


def _open_files() -> tuple[int, int]:
    """How many files this program may have open, and how many it could ask for."""
    if sys.platform == "win32":
        return _OPEN_FILES, _OPEN_FILES
    import resource  # noqa: PLC0415  # reason: Windows does not have it

    return resource.getrlimit(resource.RLIMIT_NOFILE)


def _save_no_memory(pid: int) -> None:
    """Do not let the system save the memory of a bot that crashes."""
    if sys.platform == "linux":
        import resource  # noqa: PLC0415  # reason: other systems do not have it

        with suppress(ProcessLookupError):
            _ = resource.prlimit(pid, resource.RLIMIT_CORE, (0, 0))
