"""The system calls that a fenced bot may not use, as a filter for the Linux kernel.

The fence already hides the files, the processes and the network. The filter is for what is left:
calls that could undo the bot's own core, hold up another bot, leave a message for a later one, or
reach the parts of the kernel in which most escapes were found.
"""

import platform
import struct
from collections.abc import Iterable
from typing import Final

__all__ = ["CALLS", "make_filter"]

# For each system, its number as the filter sees it, and the column in the table below.
_SYSTEMS: Final = {"x86_64": (0xC000003E, 0), "aarch64": (0xC00000B7, 1)}

CALLS: Final[dict[str, tuple[int, int]]] = {
    # Looking into another process.
    "ptrace": (101, 117),
    "process_vm_readv": (310, 270),
    "process_vm_writev": (311, 271),
    "kcmp": (312, 272),
    "pidfd_getfd": (438, 438),
    # Keys belong to the user, so a bot could leave a message there for another bot.
    "add_key": (248, 217),
    "request_key": (249, 218),
    "keyctl": (250, 219),
    # Large parts of the kernel that no bot needs.
    "io_uring_setup": (425, 425),
    "io_uring_enter": (426, 426),
    "io_uring_register": (427, 427),
    "bpf": (321, 280),
    "perf_event_open": (298, 241),
    "userfaultfd": (323, 282),
    # Another view of the files or the system.
    "mount": (165, 40),
    "umount2": (166, 39),
    "pivot_root": (155, 41),
    "chroot": (161, 51),
    "open_tree": (428, 428),
    "move_mount": (429, 429),
    "fsopen": (430, 430),
    "fsconfig": (431, 431),
    "fsmount": (432, 432),
    "fspick": (433, 433),
    "mount_setattr": (442, 442),
    "unshare": (272, 97),
    "setns": (308, 268),
    # Taking the core of another bot, or more than a fair share of it.
    "sched_setaffinity": (203, 122),
    "sched_setattr": (314, 274),
    "sched_setscheduler": (144, 119),
    "sched_setparam": (142, 118),
    "setpriority": (141, 140),
    "ioprio_set": (251, 30),
    # A bot belongs to the user who owns the files that all bots share, such as those of Python. It
    # could watch who reads them, or make the next reader wait for the disk.
    "inotify_init1": (294, 26),
    "inotify_add_watch": (254, 27),
    "fanotify_init": (300, 262),
    "fadvise64": (221, 223),
    # The whole computer shares how many of these there can be.
    "io_setup": (206, 0),
    # These depend on their arguments, or are answered in another way.
    "clone": (56, 220),
    "clone3": (435, 435),
    "fcntl": (72, 25),
    "ioctl": (16, 29),
    "socket": (41, 198),
    "socketpair": (53, 199),
}
"""The number of each call on x86-64 and on ARM."""

_ONLY_X86 = {"inotify_init": 253}
"""Calls that ARM does not have."""

_SPECIAL = {"clone", "clone3", "fcntl", "ioctl", "socket", "socketpair"}

# Instructions of the filter's small language.
_LOAD, _EQUAL, _AT_LEAST, _ANY_BIT, _RETURN = 0x20, 0x15, 0x35, 0x45, 0x06
# Where the filter finds the number of the call, the system, and the first and second argument.
_NUMBER, _SYSTEM, _FIRST, _SECOND = 0, 4, 16, 24

_ALLOW = 0x7FFF0000
_KILL = 0x80000000
_REFUSE = 0x00050000 | 1  # "Operation not permitted".
_UNKNOWN = 0x00050000 | 38  # "Function not implemented". The C library then uses `clone`.

_NAMESPACES = 0x7E020000  # The flags of `clone` that make a new view of the system.
_UNIX = 1
_TERMINAL = (0x5412, 0x541C)  # Typing into a terminal, and the console's functions.
# What a program needs of `fcntl`: copies of open files, their flags, and locks. Among the rest are
# leases, with which a bot could make everybody else wait up to 45 s for a file that it may only
# read, and hints, which stay with the file for a later bot to read.
_FILE_COMMANDS = (0, 1, 2, 3, 4, 5, 6, 7, 36, 37, 38, 1030)

type _Step = tuple[int, int, int, int]


def _call(number: int, *steps: _Step) -> Iterable[_Step]:
    """Do these steps for one call only. The last of them must return."""
    yield _EQUAL, 0, len(steps), number
    yield from steps


def make_filter(machine: str | None = None) -> bytes:
    """Make the filter.

    Args:
        machine: The processor's name, such as `x86_64`. The usual value is this computer's.

    Returns:
        The program, as `bwrap --seccomp` reads it.

    Raises:
        OSError: If the numbers of the calls are not known for this processor.
    """
    machine = machine or platform.machine()
    if machine not in _SYSTEMS:
        message = f"the fence does not know the system calls of {machine}"
        raise OSError(message)
    system, column = _SYSTEMS[machine]
    allow, refuse = (_RETURN, 0, 0, _ALLOW), (_RETURN, 0, 0, _REFUSE)
    number = {name: numbers[column] for name, numbers in CALLS.items()}
    number |= _ONLY_X86 if machine == "x86_64" else {}
    only_unix = (_LOAD, 0, 0, _FIRST), (_EQUAL, 0, 1, _UNIX), allow, refuse
    steps: list[_Step] = [
        # A program for another processor would have other numbers.
        (_LOAD, 0, 0, _SYSTEM),
        (_EQUAL, 1, 0, system),
        (_RETURN, 0, 0, _KILL),
        (_LOAD, 0, 0, _NUMBER),
        # A second set of numbers on x86-64, which hardly anyone uses.
        (_AT_LEAST, 0, 1, 0x40000000),
        refuse,
        *_call(number["clone3"], (_RETURN, 0, 0, _UNKNOWN)),
        *_call(
            number["clone"], (_LOAD, 0, 0, _FIRST), (_ANY_BIT, 0, 1, _NAMESPACES), refuse, allow
        ),
        *_call(
            number["ioctl"],
            (_LOAD, 0, 0, _SECOND),
            (_EQUAL, 1, 0, _TERMINAL[0]),
            (_EQUAL, 0, 1, _TERMINAL[1]),
            refuse,
            allow,
        ),
        *_call(
            number["fcntl"],
            (_LOAD, 0, 0, _SECOND),
            *(
                (_EQUAL, len(_FILE_COMMANDS) - place, 0, command)
                for place, command in enumerate(_FILE_COMMANDS)
            ),
            refuse,
            allow,
        ),
        *_call(number["socket"], *only_unix),
        *_call(number["socketpair"], *only_unix),
    ]
    for name, value in number.items():
        if name not in _SPECIAL:
            steps += _call(value, refuse)
    steps.append(allow)
    return b"".join(struct.pack("=HBBI", *step) for step in steps)
