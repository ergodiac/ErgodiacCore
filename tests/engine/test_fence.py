"""The fence on Linux. Each protection must hold, and the trial must notice one that does not."""

import errno
import json
import os
import re
import struct
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from outside import check_nothing_left, children, traces
from scripted import MS
from test_supervisor import SOON, fact, odd

from ergodiac.engine.supervisor import (
    BotProgram,
    Fence,
    Limits,
    ProcessSupervisor,
    Protections,
)
from ergodiac.engine.supervisor.seccomp import CALLS, make_filter

HERE = Path(__file__).parent
LIMITS = Limits(memory_bytes=300 << 20, processes=16)


def usable():
    """Say why there is no fence here, or nothing. In CI on Linux there must be one."""
    if sys.platform != "linux":
        return "the fence needs Linux"
    if "ERGODIAC_NEEDS_FENCE" in os.environ:
        return ""
    try:
        fence = Fence()
    except OSError as error:
        return str(error)
    supervisor = ProcessSupervisor([BotProgram(("python", "-c", ""), HERE)], fence)
    [bot] = supervisor.start()
    found = fact(supervisor, bot)
    supervisor.stop(0)
    log = bot.take_log().decode()
    return "" if (found.kind, log) == ("exited", "") else f"{found.kind}: {found.detail} {log}"


WHY_NOT = usable()
fenced = pytest.mark.skipif(bool(WHY_NOT), reason=f"no fence here: {WHY_NOT}")


@pytest.fixture(scope="module")
def fence():
    return Fence()


class Running:
    def __init__(self, launcher, *programs, limits=LIMITS, packages=None):
        self.before = traces()
        self.supervisor = ProcessSupervisor(programs, launcher, limits, packages=packages)

    def __enter__(self):
        return self.supervisor, *self.supervisor.start()

    def __exit__(self, *_):
        self.supervisor.stop(0)
        check_nothing_left(self.supervisor, self.before)


def units(runner=None):
    pattern = f"ergodiac-{runner or os.getpid()}-*"
    command = ["systemctl", "--user", "list-units", pattern, "--all"]
    return subprocess.run([*command, "--no-legend"], capture_output=True, check=True).stdout


# The whole.


@fenced
def test_every_protection_holds(fence):
    assert fence.problems == {}
    assert fence.protections.missing() == []


@fenced
def test_only_what_is_asked_for_is_promised(fence):
    def missing(count, limits):
        return ProcessSupervisor([odd("echo")] * count, fence, limits).protections.missing()

    assert missing(2, LIMITS) == []
    assert missing(2, None) == ["memory", "processes"]
    assert missing(fence.cores + 1, LIMITS) == ["own_core"]


@fenced
def test_nothing_is_left_in_the_system(fence):
    with Running(fence, odd("echo"), odd("exit", 3)) as (supervisor, bot, _):
        bot.send(b"x\n", asks=True)
        assert fact(supervisor, bot).line == b"x"
        assert b"ergodiac-" in units()
    until = time.monotonic() + SOON / 1000
    while units() and time.monotonic() < until:
        time.sleep(0.02)
    assert units() == b""


# The same promises as without a fence.


@fenced
def test_a_bot_talks_through_the_fence(fence):
    with Running(fence, odd("echo")) as (supervisor, bot):
        bot.send(b"one\n", asks=True)
        assert fact(supervisor, bot).line == b"one"
        bot.pause()
        bot.send(b"two\n", asks=True)
        used = bot.cpu_ns
        assert fact(supervisor, bot, 200).kind == "timeout"
        assert (bot.cpu_ns or 0) - (used or 0) < 5 * MS
        assert used
        bot.resume()
        assert fact(supervisor, bot).line == b"two"
        assert supervisor.stop(SOON) == [False]


@fenced
def test_a_paused_bot_can_be_ended(fence):
    with Running(fence, odd("echo")) as (supervisor, bot):
        bot.send(b"one\n", asks=True)
        assert fact(supervisor, bot).line == b"one"
        bot.pause()
        bot.end()
        assert fact(supervisor, bot).kind == "exited"


@fenced
@pytest.mark.xfail(
    strict=False,  # On a busy machine, the group may exist by the time of the pause.
    reason="the Python version loses a pause that comes before the bot has its group",
)
def test_a_pause_right_after_the_start_holds(fence):
    with Running(fence, odd("echo")) as (supervisor, bot):
        bot.pause()
        bot.send(b"x\n", asks=True)
        assert fact(supervisor, bot, 2000).kind == "timeout"
        bot.resume()
        assert fact(supervisor, bot).line == b"x"


@fenced
def test_a_pause_that_is_taken_back_at_once_does_not_hold(fence):
    with Running(fence, odd("echo")) as (supervisor, bot):
        bot.pause()
        bot.resume()
        bot.send(b"x\n", asks=True)
        assert fact(supervisor, bot).line == b"x"


@fenced
def test_pausing_leaves_no_file_open(fence):
    with Running(fence, odd("echo")) as (supervisor, bot):
        first = set()
        for number in range(20):
            line = b"%d" % number
            bot.pause()
            bot.send(line + b"\n", asks=True)
            bot.resume()
            assert fact(supervisor, bot).line == line
            if number == 1:  # Before the first answer, perhaps there was nothing to pause.
                first = traces()
        assert traces() <= first
        bot.end()
        assert fact(supervisor, bot).kind == "exited"
        bot.pause()  # The group is gone, and this does nothing.
        bot.resume()


@pytest.fixture
def fence_waiting_to_start(fence, monkeypatch):
    original = Fence.plan
    # Take one byte before starting systemd-run, in the same process as the launcher.
    gate = "import os, sys; os.read(0, 1); os.execvp(sys.argv[1], sys.argv[1:])"

    def plan(self, program, limits, seat):
        planned = original(self, program, limits, seat)
        return replace(planned, command=(sys.executable, "-c", gate, *planned.command))

    monkeypatch.setattr(Fence, "plan", plan)
    return fence


@fenced
@pytest.mark.parametrize("next_step", ["resume", "end", "stop"])
def test_pause_before_the_scope_exists(fence_waiting_to_start, next_step):
    known = children()
    with Running(fence_waiting_to_start, odd("echo")) as (supervisor, bot):
        bot.pause()
        until = time.monotonic() + SOON / 1000
        while list(children(known).values()) != ["T"]:
            assert time.monotonic() < until, "the launcher did not stop"
            time.sleep(0.01)
        assert not units()
        if next_step == "resume":
            bot.resume()
            assert not units()  # The launcher is still waiting for the gate byte.
            bot.send(b"!x\n", asks=True)
            assert fact(supervisor, bot).line == b"x"
        elif next_step == "end":
            bot.end()
            assert fact(supervisor, bot).kind == "exited"
        else:
            bot.send(b"!")
            assert supervisor.stop(SOON) == [False]
    until = time.monotonic() + SOON / 1000
    while units() and time.monotonic() < until:
        time.sleep(0.02)
    assert not units()


@fenced
def test_a_failed_pidfd_open_leaves_nothing(fence_waiting_to_start, monkeypatch):
    def no_pidfd(*_):
        raise OSError(errno.EMFILE, "no more file descriptors")

    monkeypatch.setattr(os, "pidfd_open", no_pidfd)
    with Running(fence_waiting_to_start, odd("echo")) as (supervisor, bot):
        found = fact(supervisor, bot)
        assert (found.kind, found.detail) == ("not_started", "no more file descriptors")
    assert not units()


@fenced
@pytest.mark.parametrize(("mode", "code"), [("exit", 3), ("signal", 9)])
def test_the_exit_code_comes_through(fence, mode, code):
    with Running(fence, odd(mode, code)) as (supervisor, bot):
        assert fact(supervisor, bot).line == b"bye"
        found = fact(supervisor, bot)
        shown = code if mode == "exit" else 128 + code
        assert (found.kind, found.detail) == ("exited", f"it ended with code {shown}")


@fenced
def test_too_much_memory_is_reported(fence):
    with Running(fence, odd("hungry")) as (supervisor, bot):
        assert fact(supervisor, bot).line == b"ready"
        bot.send(b"eat\n", asks=True)
        found = fact(supervisor, bot)
        assert (found.kind, found.detail) == ("limit_exceeded", "it used too much memory")


@fenced
def test_a_broken_limit_is_forgotten_if_the_reason_comes_before_the_end(fence, monkeypatch):
    asked = []

    def slow(*arguments):
        if arguments[0] != "show" or "Result" not in arguments:
            asked.append(arguments[0])
            return ""
        state = "failed" if "show" in asked else "active"
        asked.append("show")
        return f"ActiveState={state}\nResult=oom-kill\n"

    with Running(fence, odd("echo")) as (supervisor, bot):
        monkeypatch.setattr("ergodiac.engine.supervisor.fence._systemctl", slow)
        bot.end()
        assert fact(supervisor, bot).kind == "limit_exceeded"
        supervisor.stop(0)
        assert asked == ["show", "show", "reset-failed"]
        monkeypatch.undo()


@fenced
def test_a_bot_that_makes_programs_without_end_harms_nobody(fence):
    bomb = "import os\nwhile True:\n try: os.fork()\n except OSError: pass"
    with Running(fence, BotProgram(("python", "-c", bomb), HERE), odd("echo")) as (
        supervisor,
        _,
        other,
    ):
        for _ in range(20):
            other.send(b"x\n", asks=True)
            assert fact(supervisor, other).kind == "reply"
            time.sleep(0.02)


@fenced
def test_a_bot_sees_only_its_own_folder(fence, tmp_path):
    (tmp_path / "helper.py").write_text("name = 'helper'")
    (tmp_path / "bot.py").write_text(
        "import helper, json, os, sys\n"
        "print(json.dumps([helper.name, os.getcwd(), sorted(os.listdir('/')), sys.version_info[:2],"
        " os.listdir('/tmp')]), flush=True)\n"
    )
    with Running(fence, BotProgram(("python", "bot.py"), tmp_path)) as (supervisor, bot):
        name, folder, root, version, temporary = json.loads(fact(supervisor, bot).line)
    assert (name, folder, temporary) == ("helper", "/bot", [])
    assert set(root) <= {"bot", "python", "usr", "lib", "lib64", "bin", "dev", "tmp"}
    assert version == list(sys.version_info[:2])


# Bots and fences that do not start.


@fenced
@pytest.mark.parametrize("command", ["no-such-program", "./missing"])
def test_a_missing_program_is_the_bots_fault(fence, command):
    with Running(fence, BotProgram((command,), HERE)) as (supervisor, bot):
        found = fact(supervisor, bot)
        assert (found.kind, found.by_bot) == ("not_started", True)


@fenced
def test_a_command_arrives_as_it_was_written(fence):
    words = ["$$", "$PATH", "${XDG_RUNTIME_DIR}", "a$b", "%n"]
    code = "import json, sys; print(json.dumps(sys.argv[1:]))"
    with Running(fence, BotProgram(("python", "-c", code, *words), HERE)) as (supervisor, bot):
        assert json.loads(fact(supervisor, bot).line) == words


@fenced
def test_a_broken_fence_is_not_the_bots_fault(tmp_path):
    broken = Fence(shown={"/data": tmp_path / "missing"})
    with Running(broken, odd("echo")) as (supervisor, bot):
        found = fact(supervisor, bot)
        assert (found.kind, found.by_bot) == ("not_started", False)
        assert "missing" in found.detail
    assert set(broken.problems) == set(Protections().missing())


def test_a_missing_systemctl_is_explained_in_the_fact(monkeypatch):
    def missing(*args, **kwargs):
        raise FileNotFoundError("systemctl is missing")

    monkeypatch.setattr("ergodiac.engine.supervisor.fence.make_filter", lambda: b"")
    monkeypatch.setattr(subprocess, "run", missing)
    with Running(Fence(cores=[]), odd("echo")) as (supervisor, bot):
        found = fact(supervisor, bot)
        assert (found.kind, found.by_bot) == ("not_started", False)
        assert found.detail == "the user's systemd does not answer: systemctl is missing"


@fenced
def test_a_missing_tool_is_explained(monkeypatch, tmp_path):
    fence = Fence()
    monkeypatch.setenv("PATH", str(tmp_path))
    with Running(fence, odd("echo")) as (supervisor, bot):
        found = fact(supervisor, bot)
        assert (found.kind, found.by_bot) == ("not_started", False)
    assert set(fence.problems) == set(Protections().missing())
    assert all("No such file" in reason for reason in fence.problems.values())


@fenced
@pytest.mark.parametrize(
    "end", ["sys.exit(0)", "sys.exit(1)", "os.abort()", "os.closerange(0, 99); os._exit(1)"]
)
def test_a_bot_cannot_blame_the_fence_for_its_end(fence, end):
    # The match would then be void, and the bot would have escaped its loss.
    code = f"import os, sys; os.write(2, b'bwrap: cannot make the fence'); {end}"
    with Running(fence, BotProgram(("python", "-c", code), HERE)) as (supervisor, bot):
        assert fact(supervisor, bot).kind == "exited"
        assert bot.take_log().startswith(b"bwrap: ")


@fenced
def test_the_bots_end_when_the_runner_is_killed():
    code = """
import sys, time
from pathlib import Path
from ergodiac.engine.supervisor import BotProgram, Fence, ProcessSupervisor
clings = "import ctypes, time; ctypes.CDLL(None).prctl(1, 0); print(1, flush=True); time.sleep(60)"
bot = BotProgram(("python", "-c", clings), Path(sys.argv[1]))
supervisor = ProcessSupervisor([bot, bot], Fence())
bots = supervisor.start()
for bot in bots:
    while bot.poll(supervisor.now() + 10**10) is None:
        time.sleep(0.01)
bots[0].pause()
print("ready", flush=True)
time.sleep(60)
"""
    runner = subprocess.Popen([sys.executable, "-c", code, str(HERE)], stdout=subprocess.PIPE)
    with runner:
        assert runner.stdout is not None
        assert runner.stdout.readline() == b"ready\n"
        assert units(runner.pid).count(b".scope") >= 2
        runner.kill()
    until = time.monotonic() + SOON / 1000
    while units(runner.pid) and time.monotonic() < until:
        time.sleep(0.02)
    assert units(runner.pid) == b""


# Files that bots share, here a folder that two of them have.


def ask(fence, folder, code):
    with Running(fence, BotProgram(("python", "-c", code), folder)) as (supervisor, bot):
        return fact(supervisor, bot).line


@fenced
def test_a_bot_cannot_make_another_wait_for_a_file(fence, tmp_path):
    (tmp_path / "shared").write_text("x")
    # With a lease, the system holds up everybody else who opens the file for up to 45 s.
    attack = f"""
import ctypes, fcntl, signal, time
signal.signal(signal.SIGIO, signal.SIG_IGN)
file = open("shared")
for kind in (fcntl.F_WRLCK, fcntl.F_RDLCK):
    try: fcntl.fcntl(file, 1024, kind)
    except OSError as error: print(error.errno, flush=True)
number = {CALLS["fcntl"][os.uname().machine == "aarch64"]}
command = ctypes.c_long(1 << 32 | 1024)
print(ctypes.CDLL(None).syscall(number, file.fileno(), command, 1), flush=True)
time.sleep(60)
"""
    honest = "input(); print(open('shared').read(), flush=True); input()"
    programs = [BotProgram(("python", "-c", code), tmp_path) for code in (attack, honest)]
    with Running(fence, *programs) as (supervisor, attacker, bot):
        assert [fact(supervisor, attacker).line for _ in range(3)] == [b"1", b"1", b"-1"]
        bot.send(b"\n", asks=True)
        assert fact(supervisor, bot, 5000).line == b"x"


@fenced
@pytest.mark.parametrize("command", [1036, 1038])
def test_a_bot_cannot_leave_a_message_with_a_file(fence, tmp_path, command):
    import fcntl  # noqa: PLC0415  # reason: Windows does not have it

    (tmp_path / "shared").write_text("x")
    code = f"""
import fcntl
try: fcntl.fcntl(open("shared"), {command}, (4).to_bytes(8, "little"))
except OSError as error: print(error.errno, flush=True)
"""
    assert ask(fence, tmp_path, code) == b"1"
    with (tmp_path / "shared").open() as file:
        assert fcntl.fcntl(file, 1035, bytes(8)) == bytes(8)


@fenced
def test_a_bot_cannot_watch_a_file(fence, tmp_path):
    (tmp_path / "shared").write_text("x")
    code = """
import ctypes, os
call = ctypes.CDLL(None)
file = os.open("shared", os.O_RDONLY)
print(call.inotify_init(), call.inotify_init1(0), call.inotify_add_watch(file, b"shared", 0x20),
      call.fanotify_init(0x200, 0), call.posix_fadvise(file, ctypes.c_long(0), ctypes.c_long(0), 4),
      flush=True)
"""
    assert ask(fence, tmp_path, code) == b"-1 -1 -1 -1 1"


@fenced
def test_what_programs_do_with_open_files_still_works(fence):
    code = """
import fcntl, os, subprocess, sys, tempfile
with tempfile.TemporaryFile() as file:
    fcntl.lockf(file, fcntl.LOCK_EX)
    fcntl.flock(file, fcntl.LOCK_EX)
    os.set_inheritable(file.fileno(), True)
    os.set_blocking(file.fileno(), False)
    os.close(os.dup(file.fileno()))
    os.close(fcntl.fcntl(file, fcntl.F_DUPFD, 50))
print(subprocess.check_output([sys.executable, "-c", ""]), flush=True)
"""
    assert ask(fence, HERE, code) == b"b''"


@fenced
def test_a_bot_may_open_the_usual_number_of_files_wherever_it_runs(fence):
    """With a high number, some versions of Python need long to start a program."""
    import resource  # noqa: PLC0415  # reason: other systems do not have it

    code = "import resource; print(*resource.getrlimit(resource.RLIMIT_NOFILE))"
    now, most = resource.getrlimit(resource.RLIMIT_NOFILE)
    try:
        for ours, expected in ((most, min(most, 1024)), (min(most, 512), min(most, 512))):
            resource.setrlimit(resource.RLIMIT_NOFILE, (ours, most))
            with Running(fence, BotProgram(("python", "-c", code), HERE)) as (supervisor, bot):
                assert fact(supervisor, bot).line.split() == [b"%d" % expected] * 2
                assert fact(supervisor, bot).kind == "exited"
                assert bot.take_log() == b""
    finally:
        resource.setrlimit(resource.RLIMIT_NOFILE, (now, most))


@fenced
def test_the_memory_of_a_bot_that_crashes_is_not_saved(fence):
    code = "import resource; print(*resource.getrlimit(resource.RLIMIT_CORE), flush=True)"
    assert ask(fence, HERE, code) == b"0 0"


@fenced
def test_a_bot_cannot_keep_others_from_starting(fence):
    """The system counts the open files that a user's programs send to each other."""
    import resource  # noqa: PLC0415  # reason: other systems do not have it

    attack = """
import resource, socket, time
soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
resource.setrlimit(resource.RLIMIT_NOFILE, (hard, hard))
ends = []
sent = 0
file = open("/dev/null")
try:
    while sent < 3000:
        ends.append(socket.socketpair())
        for _ in range(5):
            socket.send_fds(ends[-1][0], [b"x"], [file.fileno()] * 100)
            sent += 100
except OSError: pass
print(sent, flush=True)
time.sleep(60)
"""
    now, most = resource.getrlimit(resource.RLIMIT_NOFILE)
    try:
        resource.setrlimit(resource.RLIMIT_NOFILE, (min(most, 1024), most))
        with Running(fence, BotProgram(("python", "-c", attack), HERE)) as (supervisor, attacker):
            assert 1000 <= int(fact(supervisor, attacker).line) < 3000
            assert ask(fence, HERE, "print(1, flush=True)") == b"1"
    finally:
        resource.setrlimit(resource.RLIMIT_NOFILE, (now, most))


@fenced
def test_threads_of_one_core_do_not_count_as_two(monkeypatch, tmp_path):
    for number, siblings in enumerate(("0,2", "1,3", "0,2", "1,3")):
        topology = tmp_path / f"cpu{number}/topology"
        topology.mkdir(parents=True)
        (topology / "thread_siblings_list").write_text(f"{siblings}\n")
    monkeypatch.setattr("ergodiac.engine.supervisor.fence._PROCESSORS", tmp_path)
    assert [Fence(cores=c).cores for c in ([0, 2], [0, 1], [2, 0, 3, 1], [0, 0])] == [1, 2, 2, 1]
    assert Fence(cores=[2, 0, 3, 1])._cores == [2, 3]


# The trial has to notice a hole.


def without(*options):
    def changed(self, folder, original=Fence._options):
        kept = list(original(self, folder))
        for option in options:
            at = kept.index(option)
            del kept[at]
        return kept

    return changed


@fenced
@pytest.mark.parametrize(
    ("options", "protection"),
    [
        (["--unshare-net"], "no_network"),
        (["--die-with-parent"], "ends_with_runner"),
        (["--clearenv"], "runner_hidden"),
        (["--unshare-pid"], "runner_hidden"),
    ],
)
def test_a_missing_option_is_noticed(monkeypatch, options, protection):
    monkeypatch.setattr(Fence, "_options", without(*options))
    monkeypatch.setattr("ergodiac.engine.supervisor.trial._SECONDS", 3)
    assert protection in Fence().problems


@fenced
def test_a_bot_that_could_outlive_its_runner_is_noticed(monkeypatch):
    def changed(self, folder, original=Fence._options):
        return ["--as-pid-1", *original(self, folder)]

    monkeypatch.setattr(Fence, "_options", changed)
    monkeypatch.setattr("ergodiac.engine.supervisor.trial._SECONDS", 3)
    assert "ends_with_runner" in Fence().problems


@fenced
def test_a_folder_that_shows_too_much_is_noticed():
    assert "files_hidden" in Fence(shown={str(Path.home()): Path.home()}).problems


@fenced
def test_a_missing_filter_is_noticed(monkeypatch):
    allow_all = struct.pack("=HBBI", 0x06, 0, 0, 0x7FFF0000)
    monkeypatch.setattr("ergodiac.engine.supervisor.fence.make_filter", lambda: allow_all)
    problems = Fence().problems
    assert {"own_core", "runner_hidden", "no_network"} <= set(problems)
    assert "keyctl" in problems["runner_hidden"]


@fenced
def test_a_filter_that_allows_leases_is_noticed(monkeypatch):
    monkeypatch.setattr(
        "ergodiac.engine.supervisor.seccomp._FILE_COMMANDS", (*range(8), 1025, 1030)
    )
    monkeypatch.setattr("ergodiac.engine.supervisor.trial._SECONDS", 3)
    assert Fence().problems == {"runner_hidden": "it could use ['fcntl']"}


@fenced
def test_a_missing_limit_is_noticed(monkeypatch):
    monkeypatch.setattr("ergodiac.engine.supervisor.trial._LIMITS", Limits())
    assert set(Fence().problems) == {"memory", "processes"}


@fenced
def test_a_trial_runner_that_cannot_start_means_nothing_holds(monkeypatch, tmp_path):
    runner = tmp_path / "runner"
    runner.write_text("#!/bin/sh\nprintf 'the runner could not start\\n' >&2\nexit 1\n")
    runner.chmod(0o700)
    python = SimpleNamespace(executable=str(runner), path=sys.path)
    monkeypatch.setattr("ergodiac.engine.supervisor.trial.sys", python)
    before = traces()
    problems = Fence().problems
    assert problems == dict.fromkeys(Protections().missing(), "the runner could not start")
    assert not units().strip()
    check_nothing_left(None, before)


@fenced
def test_a_missing_control_group_means_nothing_holds(monkeypatch, tmp_path):
    monkeypatch.setattr(Fence, "_slice", property(lambda _: tmp_path / "missing"))
    problems = Fence().problems
    assert problems == dict.fromkeys(
        Protections().missing(), "the bot's control group is missing while it is running"
    )


@fenced
def test_the_trial_ends_a_bot_that_outlives_its_runner(monkeypatch):
    original = Fence.plan
    groups = []

    def plan(self, program, limits, seat):
        planned = original(self, program, limits, seat)
        if program.command[2] == "stay":
            assert planned.group is not None
            groups.append(Path(planned.group))
        return planned

    monkeypatch.setattr(Fence, "plan", plan)
    monkeypatch.setattr(Fence, "_options", without("--die-with-parent"))
    monkeypatch.setattr("ergodiac.engine.supervisor.trial._SECONDS", 3)
    try:
        assert "ends_with_runner" in Fence().problems
        [group] = groups
        until = time.monotonic() + SOON / 1000
        while group.exists() and time.monotonic() < until:
            time.sleep(0.01)
        assert not group.exists()
    finally:
        for group in groups:
            if (kill := group / "cgroup.kill").exists():
                kill.write_bytes(b"1")


@fenced
def test_what_a_killed_runner_left_is_removed():
    gone = subprocess.Popen([sys.executable, "-c", ""])
    gone.wait()
    unit = f"ergodiac-{gone.pid}-0123456789abcdef.scope"
    command = ["systemd-run", "--user", "--scope", "--quiet", f"--unit={unit}", "sleep", "60"]
    left = subprocess.Popen(command)
    show = ["systemctl", "--user", "is-active", unit]
    until = time.monotonic() + SOON / 1000
    while subprocess.run(show, capture_output=True, check=False).stdout != b"active\n":
        assert time.monotonic() < until
        time.sleep(0.02)
    assert Fence().problems == {}
    assert left.wait(SOON / 1000) != 0


# The filter.

# This list is written out again on purpose: a call that is lost from the filter must be noticed.
REFUSED = """
    ptrace process_vm_readv process_vm_writev kcmp pidfd_getfd add_key request_key keyctl
    io_uring_setup io_uring_enter io_uring_register bpf perf_event_open userfaultfd
    mount umount2 pivot_root chroot open_tree move_mount fsopen fsconfig fsmount fspick
    mount_setattr unshare setns sched_setaffinity sched_setattr sched_setscheduler sched_setparam
    setpriority ioprio_set inotify_init1 inotify_add_watch fanotify_init fadvise64 io_setup
"""


@pytest.mark.parametrize(("system", "column"), [("x86_64", 0), ("aarch64", 1)])
def test_the_numbers_of_the_calls_are_those_of_the_kernel(system, column):
    header = Path(f"/usr/include/{system}-linux-gnu/asm/unistd_64.h")
    if not header.exists():
        pytest.skip("the kernel's header for this processor is not installed")
    known = dict(re.findall(r"#define __NR_(\w+)\s+(\d+)", header.read_text()))
    assert {name: str(numbers[column]) for name, numbers in CALLS.items()} == {
        name: known[name] for name in CALLS
    }


def judge(program, system, number, first=0, second=0):
    """Run the filter as the kernel does."""
    data = struct.pack("=IIQQQ", number, system, 0, first, second)
    steps = list(struct.iter_unpack("=HBBI", program))
    at = value = 0
    while True:
        code, yes, no, constant = steps[at]
        at += 1
        if code == 0x20:
            [value] = struct.unpack_from("=I", data, constant)
        elif code == 0x06:
            return constant
        else:
            holds = {
                0x15: value == constant,
                0x35: value >= constant,
                0x45: bool(value & constant),
            }[code]
            at += yes if holds else no


@pytest.mark.parametrize(
    ("machine", "system", "column"), [("x86_64", 0xC000003E, 0), ("aarch64", 0xC00000B7, 1)]
)
def test_what_the_filter_decides(machine, system, column):
    allow, refuse, unknown, kill = 0x7FFF0000, 0x00050001, 0x00050026, 0x80000000
    program = make_filter(machine)

    def result(name, *arguments):
        return judge(program, system, CALLS[name][column], *arguments)

    special = {"clone", "clone3", "fcntl", "ioctl", "socket", "socketpair"}
    assert {name for name in CALLS if name not in special} == set(REFUSED.split())
    assert {result(name) for name in CALLS if name not in special} == {refuse}
    assert result("clone3") == unknown
    # A thread, an ordinary child, and a child with its own view of the system.
    assert [result("clone", f) for f in (0x3D0F00, 0x1200011, 0x10000011)] == [allow, allow, refuse]
    assert [result("socket", family) for family in (1, 2, 10, 16, 40)] == [allow] + [refuse] * 4
    assert [result("socketpair", family) for family in (1, 2)] == [allow, refuse]
    assert [result("ioctl", 0, c) for c in (0x5401, 0x5412, 0x541C)] == [allow, refuse, refuse]
    # The kernel looks at 32 bits of these arguments, so the others must not hide anything.
    assert result("ioctl", 0, 0x1_0000_5412) == refuse
    used = {numbers[column] for numbers in CALLS.values()}
    if machine == "x86_64":
        assert judge(program, system, 253) == refuse  # The older `inotify_init`.
        used.add(253)
    assert {judge(program, system, n) for n in range(500) if n not in used} == {allow}
    assert judge(program, system, 0x40000000 + 1) == refuse
    assert judge(program, 0x40000003, 1) == kill


@pytest.mark.parametrize(
    ("machine", "system", "column"), [("x86_64", 0xC000003E, 0), ("aarch64", 0xC00000B7, 1)]
)
def test_only_some_commands_of_fcntl_are_allowed(machine, system, column):
    program = make_filter(machine)
    number = CALLS["fcntl"][column]
    results = {c: judge(program, system, number, 0, c) for c in [*range(1200), 1 << 31]}
    assert {c for c, result in results.items() if result == 0x7FFF0000} == {
        *range(8),  # F_DUPFD, F_GETFD, F_SETFD, F_GETFL, F_SETFL, F_GETLK, F_SETLK, F_SETLKW
        *(36, 37, 38),  # F_OFD_GETLK, F_OFD_SETLK, F_OFD_SETLKW
        1030,  # F_DUPFD_CLOEXEC
    }
    assert set(results.values()) == {0x7FFF0000, 0x00050001}
    # The kernel looks at 32 bits only.
    assert judge(program, system, number, 0, 1 << 32 | 1024) == 0x00050001


def test_an_unknown_processor_is_refused():
    with pytest.raises(OSError, match="does not know the system calls of mystery"):
        make_filter("mystery")
