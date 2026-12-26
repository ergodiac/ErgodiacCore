"""Runs the bots of a match, and reports what they did.

The rules are in `specs/supervisor/README.md`. The match loop decides what a fact means.
"""

from ergodiac.engine.supervisor.facts import Bot, Fact, FactKind, Supervisor
from ergodiac.engine.supervisor.fence import Fence, FenceError
from ergodiac.engine.supervisor.launch import (
    BotProgram,
    Launched,
    Launcher,
    Limits,
    PlainLauncher,
    Protections,
)
from ergodiac.engine.supervisor.process import ProcessSupervisor

__all__ = [
    "Bot",
    "BotProgram",
    "Fact",
    "FactKind",
    "Fence",
    "FenceError",
    "Launched",
    "Launcher",
    "Limits",
    "PlainLauncher",
    "ProcessSupervisor",
    "Protections",
    "Supervisor",
]
