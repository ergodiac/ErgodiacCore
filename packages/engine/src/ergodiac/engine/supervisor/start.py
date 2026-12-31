"""Carries out a plan in Python."""

import signal
import sys

from ergodiac.engine.supervisor.fence import start_fenced
from ergodiac.engine.supervisor.launch import Launched, start_plain
from ergodiac.engine.supervisor.plan import Plan

__all__ = ["start"]


def start(plan: Plan) -> Launched:
    """Start a bot from its plan, or raise OSError if it cannot be started."""
    if sys.platform == "win32":
        from ergodiac.engine.supervisor.windows import start_job  # noqa: PLC0415  # reason: only defined on Windows

        return start_job(plan)
    if signal.getsignal(signal.SIGCHLD) == signal.SIG_IGN:
        message = (
            "the program that runs the match ignores SIGCHLD, so the end of a bot "
            "cannot be followed. Restore the default action before the match."
        )
        raise OSError(message)
    if plan.group is not None:
        return start_fenced(plan)
    return start_plain(plan)
