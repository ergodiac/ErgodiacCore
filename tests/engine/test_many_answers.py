from test_supervisor import fact, odd, running


def test_each_request_allows_one_more_line():
    """A bot may write 101 lines too many, but the lines that answer a request do not count."""
    with running(odd("echo")) as (supervisor, bot):
        for number in range(250):
            bot.send(b"%d\n" % number, asks=True)
            seen = fact(supervisor, bot)
            assert (seen.kind, seen.line) == ("reply", b"%d" % number)
