"""Ending a bot while the runner has changed its process settings."""

import os

from test_fence import Running, fenced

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
