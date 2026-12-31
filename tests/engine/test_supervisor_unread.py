"""Partial writes count towards the Python supervisor's unread limit."""

from ergodiac.engine.supervisor.process import _Changes, _ProcessBot


def test_bytes_written_from_an_unfinished_message_no_longer_wait():
    mib = 1 << 20
    bot = _ProcessBot(_Changes(), None)
    written = 0
    at_deadline = None

    class Pipe:
        def __enter__(self):
            return self

        def __exit__(self, *error):
            pass

        def write(self, data):
            nonlocal written, at_deadline
            if written == mib + mib // 2:
                at_deadline = bot.poll(0)
                raise BrokenPipeError
            size = min(len(data), 32 << 10)
            written += size
            return size

    for _ in range(8):
        bot.send(b"x" * mib)
    bot.send(b"x" * mib + b"\n")
    bot._write(Pipe())  # pyright: ignore[reportArgumentType]  # reason: only write and context management are used
    assert at_deadline is not None
    assert at_deadline.kind == "timeout"
