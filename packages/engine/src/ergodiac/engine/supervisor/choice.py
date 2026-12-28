"""Choose the supervisor for a match or a trial of the fence."""

import os
import sys
from collections.abc import Sequence
from importlib import import_module
from pathlib import Path
from typing import cast

from ergodiac.engine.supervisor.facts import Supervisor
from ergodiac.engine.supervisor.launch import BotProgram, Launcher, Limits
from ergodiac.engine.supervisor.packages import Packages
from ergodiac.engine.supervisor.process import NativePackage, ProcessSupervisor, RustSupervisor
from ergodiac.engine.version import __version__

__all__ = ["make_supervisor"]


def make_supervisor(
    programs: Sequence[BotProgram],
    launcher: Launcher,
    limits: Limits | None = None,
    *,
    copies: Path | None = None,
    packages: Packages | None = None,
) -> Supervisor:
    """Prepare the supervisor selected for this match.

    Args:
        programs: The bots, in seat order.
        launcher: Plans how they start.
        limits: What each may use.
        copies: An empty folder for the private copies of what each bot is sent.
        packages: What every bot may import, besides what comes with Python.

    Returns:
        The Rust supervisor if available on Linux, or the Python supervisor.

    Raises:
        ValueError: The supervisor setting is invalid, or the native package needs attention.
    """
    native = _native()
    if native is None:
        return ProcessSupervisor(programs, launcher, limits, copies=copies, packages=packages)
    return RustSupervisor(native, programs, launcher, limits, copies=copies, packages=packages)


def _native() -> NativePackage | None:
    choice = os.environ.get("ERGODIAC_SUPERVISOR")
    if choice not in (None, "rust", "python"):
        raise ValueError("Set ERGODIAC_SUPERVISOR to rust or python.")
    if choice == "python":
        return None
    if sys.platform != "linux":
        if choice == "rust":
            raise ValueError("The Rust supervisor needs Linux. Set ERGODIAC_SUPERVISOR to python.")
        return None
    try:
        module = cast("object", import_module("ergodiac.native"))
        native = cast("NativePackage", module)
    except ImportError as error:
        if isinstance(error, ModuleNotFoundError) and error.name == "ergodiac.native":
            if choice is None:
                return None
            raise ValueError("Install ergodiac-native to use the Rust supervisor.") from error
        raise ValueError(
            "Reinstall ergodiac-native or set ERGODIAC_SUPERVISOR to python."
        ) from error
    if not hasattr(native, "__version__") or not hasattr(native, "Match"):
        raise ValueError("Reinstall ergodiac-native or set ERGODIAC_SUPERVISOR to python.")
    if native.__version__ != __version__:
        advice = "set ERGODIAC_SUPERVISOR to python"
        raise ValueError(f"Install ergodiac-native {__version__} to match the engine, or {advice}.")
    return native
