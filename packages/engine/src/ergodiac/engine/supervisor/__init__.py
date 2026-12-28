"""Runs the bots of a match, and reports what they did.

The rules are in `specs/supervisor/README.md`. The match loop decides what a fact means.
"""

from ergodiac.engine.supervisor.choice import make_supervisor
from ergodiac.engine.supervisor.facts import Bot, Fact, FactKind, Supervisor
from ergodiac.engine.supervisor.fence import Fence, FenceError
from ergodiac.engine.supervisor.launch import (
    BotProgram,
    Endable,
    Launcher,
    Limits,
    PlainLauncher,
    Protections,
)
from ergodiac.engine.supervisor.packages import Packages, read_packages
from ergodiac.engine.supervisor.plan import Plan
from ergodiac.engine.supervisor.process import ProcessSupervisor
from ergodiac.engine.supervisor.windows import JobLauncher

__all__ = [
    "Bot",
    "BotProgram",
    "Endable",
    "Fact",
    "FactKind",
    "Fence",
    "FenceError",
    "JobLauncher",
    "Launcher",
    "Limits",
    "Packages",
    "PlainLauncher",
    "Plan",
    "ProcessSupervisor",
    "Protections",
    "Supervisor",
    "make_supervisor",
    "read_packages",
]
