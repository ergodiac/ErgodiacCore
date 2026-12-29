"""The deadline includes the instant at which a fact arrived."""

from queue import SimpleQueue

from test_supervisor import LAUNCHER, SOON, fact, odd, running

from ergodiac.engine.supervisor import BotProgram, Fact, make_supervisor
from ergodiac.engine.supervisor import process as python_supervisor


def test_reply_at_the_deadline_counts(monkeypatch):
    if make_supervisor([], LAUNCHER).report["implementation"] == "rust":
        # The native reader records one timestamp for the lines from a single pipe read.
        program = BotProgram(
            command=("python", "-c", "import os; os.write(1, b'first\\nsecond\\n')"),
            folder=odd("echo").folder,
        )
        with running(program) as (supervisor, bot):
            first = fact(supervisor, bot)
            assert first.line == b"first"
            reply = bot.poll(first.at)
            assert reply == Fact("reply", first.at, b"second")
        return

    # Observe the timestamp without consuming the reply from the public poll queue.
    replies = SimpleQueue()

    def observe(*args, **kwargs):
        observed = Fact(*args, **kwargs)
        if observed.kind == "reply":
            replies.put(observed)
        return observed

    monkeypatch.setattr(python_supervisor, "Fact", observe)
    with running(odd("echo")) as (_, bot):
        bot.send(b"one\n", asks=True)
        reply = replies.get(timeout=SOON / 1000)
        assert bot.poll(reply.at - 1) == Fact("timeout", reply.at - 1)
        assert bot.poll(reply.at) == reply


def test_exit_at_the_deadline_counts():
    with running(odd("exit", 3)) as (supervisor, bot):
        assert fact(supervisor, bot).line == b"bye"
        ended = fact(supervisor, bot)
        assert ended.kind == "exited"
        assert bot.poll(ended.at - 1) == Fact("timeout", ended.at - 1)
        assert bot.poll(ended.at) == ended
