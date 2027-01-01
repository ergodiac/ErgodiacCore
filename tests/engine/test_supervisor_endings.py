"""Ending a bot while the runner has changed its process settings."""

import os
import shlex
import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from test_fence import Running, fenced, units
from test_supervisor import HERE, odd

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


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no SIGCHLD")
def test_ignored_sigchld_leaves_no_bot_child():
    # Both bot processes have their own time limit in case the test runner is killed.
    bot_code = """
import os, signal, sys
signal.alarm(12)
child = os.fork() if sys.platform == "linux" else None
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
    if found.kind == "reply" and sys.platform == "linux":
        child_fd = os.pidfd_open(int(found.line))
        child = select.poll()
        child.register(child_fd, select.POLLIN)
        try:
            bot.send(b"end\n", asks=True)
            found = next_fact(bot)
            child.poll(1000)
        finally:
            with suppress(ProcessLookupError):
                signal.pidfd_send_signal(child_fd, signal.SIGKILL)
            gone = child.poll(1000)
            os.close(child_fd)
            assert gone, "could not clean up the test child"
    assert (found.kind, found.by_bot, found.detail) == (
        "not_started",
        False,
        "the program that runs the match ignores SIGCHLD, so the end of a bot cannot be followed. "
        "Restore the default action before the match.",
    ), found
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


@fenced
def test_a_slow_reset_clears_the_failed_scope(monkeypatch, tmp_path):
    systemctl = shutil.which("systemctl")
    assert systemctl is not None
    wrapper = tmp_path / "systemctl"
    wrapper.write_text(
        "#!/bin/sh\n"
        'if [ "$2" = reset-failed ]; then /bin/sleep 3.2; fi\n'
        f'exec {shlex.quote(systemctl)} "$@"\n'
    )
    wrapper.chmod(0o700)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)

    fence = Fence()
    plan = fence.plan
    scopes = []

    def remember_scope(program, limits, seat):
        planned = plan(program, limits, seat)
        assert planned.group is not None
        scopes.append(Path(planned.group).name)
        return planned

    monkeypatch.setattr(fence, "plan", remember_scope)
    try:
        with Running(fence, odd("hungry")) as (supervisor, bot):
            assert _next_fact(supervisor, bot).line == b"ready"
            bot.send(b"eat\n", asks=True)
            assert _next_fact(supervisor, bot).kind == "limit_exceeded"
        assert not units()
    finally:
        for scope in scopes:
            subprocess.run(
                [systemctl, "--user", "reset-failed", scope],
                timeout=5,
                capture_output=True,
                check=False,
            )


@fenced
@pytest.mark.parametrize(
    ("load", "state"), [("not-found", "inactive"), ("loaded", "inactive"), ("loaded", "active")]
)
def test_a_scope_left_after_early_stop_is_cleared(monkeypatch, tmp_path, load, state):
    systemctl = shutil.which("systemctl")
    assert systemctl is not None
    failed = tmp_path / "failed-scope"
    stopped = tmp_path / "stopped-scope"
    wrapper = tmp_path / "systemctl"
    wrapper.write_text(
        "#!/bin/sh\n"
        f"failed={shlex.quote(str(failed))}\n"
        f"stopped={shlex.quote(str(stopped))}\n"
        'case "$2:$3" in\n'
        "  show:ergodiac-*.scope)\n"
        f'    if [ -f "$failed" ] && [ "{state}" = inactive ]; then\n'
        "      printf 'LoadState=loaded\\nActiveState=failed\\nResult=resources\\n'\n"
        "    else\n"
        '      : > "$failed"\n'
        f"      printf 'LoadState={load}\\nActiveState={state}\\nResult=success\\n'\n"
        "    fi ;;\n"
        '  stop:ergodiac-*.scope) : > "$stopped" ;;\n'
        f'  reset-failed:ergodiac-*.scope) if [ "{state}" = inactive ] '
        '|| [ -f "$stopped" ]; then /bin/rm -f -- "$failed"; fi ;;\n'
        f'  *) exec {shlex.quote(systemctl)} "$@" ;;\n'
        "esac\n"
    )
    wrapper.chmod(0o700)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)
    fence = Fence()
    plan = fence.plan

    def gate_scope(program, limits, seat):
        planned = plan(program, limits, seat)
        gate = "import signal; signal.alarm(5); print('ready', flush=True); input()"
        return replace(
            planned,
            command=(sys.executable, "-c", gate),
            files=(),
            status=None,
            arguments=(),
        )

    monkeypatch.setattr(fence, "plan", gate_scope)
    with Running(fence, odd("echo")) as (supervisor, bot):
        assert _next_fact(supervisor, bot).line == b"ready"
        bot.end()
        assert _next_fact(supervisor, bot).kind == "exited"
    assert not failed.exists()


@fenced
def test_a_stubborn_bot_of_a_killed_runner_ends_at_once():
    runner = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
    unit = f"ergodiac-{runner.pid}-{os.urandom(8).hex()}.scope"
    code = (
        "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
        "print('ready', flush=True); time.sleep(60)"
    )
    command = ["systemd-run", "--user", "--scope", "--quiet", f"--unit={unit}"]
    with subprocess.Popen([*command, sys.executable, "-c", code], stdout=subprocess.PIPE) as left:
        try:
            assert left.stdout is not None
            assert left.stdout.readline() == b"ready\n"
            runner.communicate()  # From now on, any fence on this computer may end the bot.
            assert Fence().problems is not None
            # Asked politely, it would go on until systemd loses patience after 90 seconds.
            assert left.wait(5) != 0
        finally:
            runner.kill()
            left.kill()
            stop = ["systemctl", "--user", "stop", unit]
            subprocess.run(stop, timeout=5, capture_output=True, check=False)
