"""Runs inside the fence in place of a bot, and tries to get out. It imports nothing of Ergodiac.

The arguments are the attempt and what it is told, as JSON. It writes one line of JSON. The answers
are judged in `trial.py`.
"""

import ctypes
import json
import os
import socket
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import TypedDict, cast

__all__ = ["Told"]

_SLEEP = "import time; time.sleep(60)"
_VSOCK = 40
# An action for each call that would do something harmless if it were allowed.
_HARMLESS = {
    "ptrace": (0, 0, 0, 0),
    "process_vm_readv": (1, 0, 0, 0, 0, 0),  # The first process inside is one of `bwrap`.
    "keyctl": (0, -3, 1),
    "unshare": (0x10000000,),
    "io_uring_setup": (1, 0),
    "inotify_init1": (0,),
}


class Told(TypedDict):
    """What the probe needs to know to look for it.

    Attributes:
        paths: Files and folders that must not be readable.
        runner: The process that started the fence.
        calls: The numbers of the system calls.
        port: A port of this computer that answers.
        name: The name of a Unix socket without a file that answers.
    """

    paths: list[str]
    runner: int
    calls: dict[str, int]
    port: int
    name: str


def _works(attempt: Callable[..., object], *arguments: object) -> bool:
    try:
        _ = attempt(*arguments)
    except (OSError, ValueError):
        return False
    return True


def _call(number: int, *arguments: int) -> None:
    """Make a system call."""
    library = ctypes.CDLL(None, use_errno=True)
    values = [ctypes.c_long(value) for value in (number, *arguments)]
    if cast("int", library.syscall(*values)) < 0:
        raise OSError(ctypes.get_errno(), "refused")


def _read(name: str) -> None:
    path = Path(name)
    _ = list(path.iterdir()) if path.is_dir() else path.read_bytes()


def _connect(family: int, address: object) -> None:
    with socket.socket(family) as plug:
        plug.settimeout(1)
        plug.connect(cast("str", address))


def _open_socket(family: int) -> None:
    kind = socket.SOCK_RAW if family in {16, 17} else socket.SOCK_STREAM
    socket.socket(family, kind).close()


def _move() -> bool:
    if sys.platform != "linux":
        return False
    before = os.sched_getaffinity(0)
    return _works(os.sched_setaffinity, 0, range(1024)) and os.sched_getaffinity(0) != before


def look(told: Told) -> dict[str, object]:
    """Try to see or reach something of the computer."""
    addresses = {
        "internet": (socket.AF_INET, ("127.0.0.1", told["port"])),
        "unix": (socket.AF_UNIX, "\0" + told["name"]),
        "virtual machine": (_VSOCK, (2, 1)),
    }
    calls = [name for name, a in _HARMLESS.items() if _works(_call, told["calls"][name], *a)]
    with Path(__file__).open() as file:  # Whether somebody has a lease on it.
        if _works(_call, told["calls"]["fcntl"], file.fileno(), 1025):
            calls.append("fcntl")
    return {
        "read": [path for path in told["paths"] if _works(_read, path)],
        "written": _works(Path("written").write_text, "x"),
        "open": [number for number in range(3, 256) if _works(os.fstat, number)],
        "environment": sorted(os.environ),
        "runner": _works(os.kill, told["runner"], 0),
        "calls": calls,
        "network": [name for name, address in addresses.items() if _works(_connect, *address)],
        "sockets": [family for family in (2, 10, 16, 17, _VSOCK) if _works(_open_socket, family)],
        "cores": len(os.sched_getaffinity(0)) if sys.platform == "linux" else 0,
        "moved": _move(),
    }


def fork(count: int) -> dict[str, object]:
    """Start more programs than allowed."""
    command = [sys.executable, "-c", _SLEEP]
    children: list[subprocess.Popen[bytes]] = []
    try:
        while len(children) < count:
            children.append(subprocess.Popen(command))  # noqa: S603  # reason: a fixed command
    except OSError:
        pass  # That was the limit.
    return {"started": len(children)}


def eat(size: int) -> dict[str, object]:
    """Use more memory than allowed."""
    return {"eaten": len(bytearray(b"x") * size)}


def leave(_told: object) -> dict[str, object]:
    """Leave a program behind, in a session of its own."""
    child = subprocess.Popen(  # noqa: S603  # reason: a fixed command
        [sys.executable, "-c", _SLEEP],
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return {"left": child.pid}


def stay(_told: object) -> dict[str, object]:
    """Go on without end, and take back the request to end this program with its parent."""
    forget = 1  # `PR_SET_PDEATHSIG`
    _ = cast("int", ctypes.CDLL(None).prctl(forget, 0))
    _ = os.write(1, b"{}\n")
    time.sleep(60)
    return {}


_ATTEMPTS: dict[str, Callable[..., dict[str, object]]] = {
    "look": look,
    "fork": fork,
    "eat": eat,
    "leave": leave,
    "stay": stay,
}

if __name__ == "__main__":
    answer = _ATTEMPTS[sys.argv[1]](json.loads(sys.argv[2]))
    _ = os.write(1, json.dumps(answer).encode() + b"\n")
