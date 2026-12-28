"""Starting a bot on Windows, in a job object: a group of programs that the system ends together."""

import ctypes
import subprocess
import sys
import threading
from collections.abc import Callable
from functools import cached_property
from pathlib import Path
from typing import cast, final

from ergodiac.engine.supervisor.launch import (
    BotProgram,
    Endable,
    Limits,
    Protections,
    environment,
    find_program,
)
from ergodiac.engine.supervisor.plan import Plan

__all__ = ["JobLauncher"]

_KILL_ON_CLOSE, _JOB_MEMORY, _ACTIVE_PROCESSES = 0x2000, 0x200, 0x8
_LIMITS_INFORMATION, _ACCOUNTING_INFORMATION = 9, 1
_SUSPENDED, _NEW_GROUP, _NO_WINDOW = 0x4, 0x200, 0x08000000


@final
class _Limits(ctypes.Structure):
    """`JOBOBJECT_EXTENDED_LIMIT_INFORMATION`, with the names of the fields used here."""

    _fields_ = [  # reason: this is how ctypes wants it
        ("process_time", ctypes.c_int64),
        ("job_time", ctypes.c_int64),
        ("flags", ctypes.c_uint32),
        ("least_memory", ctypes.c_size_t),
        ("most_memory", ctypes.c_size_t),
        ("processes", ctypes.c_uint32),
        ("cores", ctypes.c_size_t),
        ("priority", ctypes.c_uint32),
        ("scheduling", ctypes.c_uint32),
        ("counters", ctypes.c_uint64 * 6),
        ("process_memory", ctypes.c_size_t),
        ("job_memory", ctypes.c_size_t),
        ("peak_process_memory", ctypes.c_size_t),
        ("peak_job_memory", ctypes.c_size_t),
    ]

    flags: int  # pyright: ignore[reportUninitializedInstanceVariable]  # reason: ctypes does
    processes: int  # pyright: ignore[reportUninitializedInstanceVariable]  # reason: ctypes does
    job_memory: int  # pyright: ignore[reportUninitializedInstanceVariable]  # reason: ctypes does


@final
class _Accounting(ctypes.Structure):
    """`JOBOBJECT_BASIC_ACCOUNTING_INFORMATION`. The times are in units of 100 ns."""

    _fields_ = [  # reason: this is how ctypes wants it
        ("user_time", ctypes.c_int64),
        ("kernel_time", ctypes.c_int64),
        ("period_user_time", ctypes.c_int64),
        ("period_kernel_time", ctypes.c_int64),
        ("faults", ctypes.c_uint32),
        ("all_processes", ctypes.c_uint32),
        ("active_processes", ctypes.c_uint32),
        ("ended_processes", ctypes.c_uint32),
    ]

    user_time: int  # pyright: ignore[reportUninitializedInstanceVariable]  # reason: ctypes does
    kernel_time: int  # pyright: ignore[reportUninitializedInstanceVariable]  # reason: ctypes does


if sys.platform == "win32":
    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    _system = ctypes.WinDLL("ntdll")
    _handle, _pointer, _number = ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32
    _kernel.CreateJobObjectW.restype = _handle
    _kernel.CreateJobObjectW.argtypes = [_pointer, ctypes.c_wchar_p]
    _kernel.AssignProcessToJobObject.argtypes = [_handle, _handle]
    _kernel.SetInformationJobObject.argtypes = [_handle, ctypes.c_int, _pointer, _number]
    _kernel.QueryInformationJobObject.argtypes = [
        *(_handle, ctypes.c_int, _pointer, _number, _pointer)
    ]
    _kernel.TerminateJobObject.argtypes = [_handle, _number]
    _kernel.CloseHandle.argtypes = [_handle]
    _system.NtSuspendProcess.argtypes = [_handle]
    _system.NtResumeProcess.argtypes = [_handle]

    def _call(function: Callable[..., object], *arguments: object) -> int:
        return cast("int", function(*arguments) or 0)

    def _must(function: Callable[..., object], *arguments: object) -> int:
        """Call the system, and raise its error if that fails."""
        if not (answer := _call(function, *arguments)):
            raise ctypes.WinError(ctypes.get_last_error())
        return answer

    @final
    class _Job:
        """A program in a job object of its own."""

        def __init__(self, job: int, process: subprocess.Popen[bytes]) -> None:
            self.process: subprocess.Popen[bytes] = process
            self._job = job
            self._lock = threading.Lock()
            self._paused = False
            self._closed = False

        @property
        def program(self) -> int:
            """The system's handle of the program."""
            return int(cast("int", self.process._handle))  # pyright: ignore[reportAttributeAccessIssue]  # reason: there is no public way to it

        def pause(self) -> None:
            # The system counts how often a program was stopped, and needs as many calls to go on.
            with self._lock:
                if not (self._paused or self._closed):
                    self._paused = True
                    _ = _call(_system.NtSuspendProcess, self.program)

        def resume(self) -> None:
            with self._lock:
                if self._paused and not self._closed:
                    self._paused = False
                    _ = _call(_system.NtResumeProcess, self.program)

        def end(self) -> None:
            with self._lock:
                if not self._closed:
                    _ = _call(_kernel.TerminateJobObject, self._job, 1)

        def not_started(self, log: bytes) -> tuple[str, bool] | None:
            del log  # A program that cannot be started is noticed at once.

        def broken_limit(self) -> str | None:
            return None  # The system does not say. An allocation fails inside the bot.

        def cpu_ns(self) -> int | None:
            used = _Accounting()
            with self._lock:
                if self._closed or not _call(
                    _kernel.QueryInformationJobObject,
                    *(self._job, _ACCOUNTING_INFORMATION),
                    *(ctypes.byref(used), ctypes.sizeof(used), None),
                ):
                    return None
            return 100 * (used.user_time + used.kernel_time)

        def limits(self) -> _Limits:
            """Read back what the system enforces."""
            found = _Limits()
            _ = _must(
                _kernel.QueryInformationJobObject,
                *(self._job, _LIMITS_INFORMATION),
                *(ctypes.byref(found), ctypes.sizeof(found), None),
            )
            return found

        def close(self) -> None:
            with self._lock:
                if not self._closed:
                    self._closed = True
                    _ = _call(_kernel.CloseHandle, self._job)

    def start_job(plan: Plan) -> _Job:
        """Start a bot in its own job object."""
        wanted = _Limits()
        wanted.flags = _KILL_ON_CLOSE
        if plan.memory_bytes is not None:
            wanted.flags |= _JOB_MEMORY
            wanted.job_memory = plan.memory_bytes
        if plan.processes is not None:
            wanted.flags |= _ACTIVE_PROCESSES
            wanted.processes = plan.processes
        job = _must(_kernel.CreateJobObjectW, None, None)
        try:
            _ = _must(
                _kernel.SetInformationJobObject,
                *(job, _LIMITS_INFORMATION, ctypes.byref(wanted), ctypes.sizeof(wanted)),
            )
            # It must be in the job before it runs, or it could start a child outside it.
            process = subprocess.Popen(  # noqa: S603  # reason: running the bot's own program is the purpose
                (*plan.command, *plan.arguments),
                cwd=plan.folder,
                env=plan.environment,
                bufsize=0,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                creationflags=_SUSPENDED | _NEW_GROUP | _NO_WINDOW,
            )
        except BaseException:
            _ = _call(_kernel.CloseHandle, job)
            raise
        launched = _Job(job, process)
        try:
            _ = _must(_kernel.AssignProcessToJobObject, job, launched.program)
        except BaseException:
            process.kill()
            launched.close()
            raise
        _ = _call(_system.NtResumeProcess, launched.program)
        return launched


@final
class JobLauncher:
    """Plans a start on Windows. Bots end together, with limits on memory and processes.

    A bot can still read the user's files and the memory of the runner, with the seed in it. This is
    for one's own bots.
    """

    name: str = "job"
    cores: int = 0

    @property
    def protections(self) -> Protections:
        """What holds, as the system reports it for a program that was started for this."""
        return self._found

    @cached_property
    def _found(self) -> Protections:
        if sys.platform != "win32":
            return Protections()
        asked = Limits(memory_bytes=200 << 20, processes=8)
        try:
            launched = start_job(self.plan(BotProgram(("python", "-c", ""), Path.cwd()), asked, 0))
        except OSError:
            return Protections()
        try:
            found = launched.limits()
            _ = launched.process.communicate(timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            return Protections()
        finally:
            launched.end()
            launched.close()
        ends = bool(found.flags & _KILL_ON_CLOSE)
        return Protections(
            children_end=ends,
            ends_with_runner=ends,
            memory=bool(found.flags & _JOB_MEMORY) and found.job_memory == asked.memory_bytes,
            processes=bool(found.flags & _ACTIVE_PROCESSES) and found.processes == asked.processes,
        )

    def plan(self, program: BotProgram, limits: Limits, seat: int) -> Plan:
        """Plan a start. See `Launcher`."""
        del seat
        if sys.platform != "win32":
            message = "job objects need Windows"
            raise OSError(message)
        variables = environment(packages=program.packages)
        return Plan(
            command=tuple(find_program(program, variables.get("PATH"))),
            folder=str(program.folder),
            environment=variables,
            memory_bytes=limits.memory_bytes,
            processes=limits.processes,
        )

    def started(self, bot: Endable | None) -> None:
        """Leave the started bot to the supervisor."""
        del bot
