"""Ending a bot while the runner has changed its process settings."""

import os
import subprocess
import sys

import pytest
from test_fence import Running, fenced
from test_supervisor import HERE

from ergodiac.engine.supervisor import BotProgram, Fence


def _next_fact(supervisor, bot):
    deadline = supervisor.now() + 5_000_000_000
    while True:
        seen = supervisor.changes()
        if (found := bot.poll(deadline)) is not None:
            return found
        assert supervisor.now() < deadline, "the supervisor did not report a fact"
        supervisor.wait(seen, deadline)


@fenced
def test_a_fenced_bot_exits_with_a_late_inheritable_file(tmp_path):
    code = "import signal; signal.alarm(12); print('ready', flush=True); input()"
    program = BotProgram(("python", "-c", code), tmp_path)
    with Running(Fence(), program) as (supervisor, bot):
        assert _next_fact(supervisor, bot).line == b"ready"
        with (tmp_path / "runner-file").open("wb") as file:
            inheritable = True
            os.set_inheritable(file.fileno(), inheritable)
            bot.send(b"end\n", asks=True)
            found = _next_fact(supervisor, bot)
            assert (found.kind, found.detail) == ("exited", "it ended with code 0")
            assert os.get_inheritable(file.fileno())


@pytest.mark.skipif(sys.platform != "linux", reason="uses a Linux process handle")
def test_ignored_sigchld_leaves_no_bot_child():
    # Both bot processes have their own time limit in case the test runner is killed.
    bot_code = """
import os, signal
signal.alarm(12)
child = os.fork()
if child == 0:
    signal.alarm(12)
    while True:
        signal.pause()
print(child, flush=True)
input()
os._exit(7)
"""
    runner_code = r"""
import os, select, signal, sys
from contextlib import suppress
from pathlib import Path
from ergodiac.engine.supervisor import BotProgram, PlainLauncher, make_supervisor

signal.signal(signal.SIGCHLD, signal.SIG_IGN)
program = BotProgram(("python", "-c", sys.argv[1]), Path.cwd())
supervisor = make_supervisor([program], PlainLauncher())

def next_fact(bot):
    deadline = supervisor.now() + 3_000_000_000
    while True:
        seen = supervisor.changes()
        found = bot.poll(deadline)
        if found is not None:
            return found
        assert supervisor.now() < deadline, "the supervisor did not report a fact"
        supervisor.wait(seen, deadline)

try:
    [bot] = supervisor.start()
    found = next_fact(bot)
    if found.kind == "not_started":
        assert supervisor.report["implementation"] == "rust"
        assert not found.by_bot and "SIGCHLD is ignored" in found.detail, found
    else:
        assert found.kind == "reply", found
        child_fd = os.pidfd_open(int(found.line))
        child = select.poll()
        child.register(child_fd, select.POLLIN)
        try:
            bot.send(b"end\n", asks=True)
            found = next_fact(bot)
            assert child.poll(1000), f"the bot left a running child after {found}"
            assert found.kind == "exited", found
        finally:
            with suppress(ProcessLookupError):
                signal.pidfd_send_signal(child_fd, signal.SIGKILL)
            gone = child.poll(1000)
            os.close(child_fd)
            assert gone, "could not clean up the test child"
    assert signal.getsignal(signal.SIGCHLD) == signal.SIG_IGN
finally:
    supervisor.stop(0)
"""
    result = subprocess.run(
        [sys.executable, "-c", runner_code, bot_code],
        cwd=HERE,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert result.returncode == 0, result.stderr
