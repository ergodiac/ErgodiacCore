"""How the library helps the author of a bot: random moves, numbers, reports and saved messages."""

import os
import subprocess
import sys
from random import Random
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from talk import END, act, bot, event, hello, start, talk

from ergodiac.core.clock import Clock
from ergodiac.core.legal import Items, LegalAction, ListOf, Number, Option, violation
from ergodiac.sdk import Request

TAKE_ONE = """
def act(self, request):
    return {"kind": "take", "count": 1}
"""

RNG = Random(5)  # noqa: S311  # reason: test data that is the same each time
NAMES = st.sampled_from(["a", "b", "c"])
VALUES: st.SearchStrategy[list[Any]] = st.lists(
    st.none()
    | st.booleans()
    | st.integers(-5, 5)
    | st.text("abé", max_size=3)
    | st.lists(st.integers(0, 3), max_size=2),
    max_size=6,
    unique_by=repr,
)
WHOLE = st.integers(-(2**53) + 1, 2**53 - 1) | st.integers(-9, 9)
RANGES = st.tuples(WHOLE, WHOLE).map(sorted)
DECIMALS = st.floats(allow_nan=False, allow_infinity=False)


@st.composite
def item_lists(draw):
    items, repeats = draw(VALUES), draw(st.booleans())
    longest = draw(st.integers(0, 9))
    most = longest if repeats and items else min(longest, len(items))
    least = draw(st.integers(0, most))
    return Items(items=tuple(items), min_items=least, max_items=longest, repeats=repeats)


@st.composite
def fixed_decimals(draw):
    places = draw(st.integers(1, 15))
    whole = st.integers(-(10**15), 10**15) | st.integers(-9, 9)
    low, high = sorted((draw(whole), draw(whole)))
    return Number(min=low / 10**places, max=high / 10**places, integer=False, places=places)


SINGLE = (
    st.builds(lambda r, step: Number(min=r[0], max=r[1], step=step), RANGES, st.integers(1, 9))
    | st.tuples(DECIMALS, DECIMALS)
    .map(sorted)
    .map(lambda r: Number(min=r[0], max=r[1], integer=False))
    | fixed_decimals()
    | VALUES.filter(bool).map(lambda values: Option(options=tuple(values)))
)
OBJECTS = st.builds(
    lambda each, least, more: ListOf(each=each, min_items=least, max_items=least + more),
    st.dictionaries(NAMES, SINGLE, min_size=1, max_size=3),
    st.integers(0, 3),
    st.integers(0, 3),
)
RULES = SINGLE | item_lists() | OBJECTS
ENTRIES = st.builds(LegalAction, kind=NAMES, fields=st.dictionaries(NAMES, RULES, max_size=3))


@given(st.lists(ENTRIES, min_size=1, max_size=4), st.randoms(use_true_random=False))
def test_a_random_move_is_legal_by_the_rules_of_the_core(legal, rng):
    sent = [entry.model_dump(mode="json", exclude_unset=True) for entry in legal]
    request = Request(observation={}, legal=sent, rng=rng)
    assert [violation(request.random_action(), legal) for _ in range(5)] == [None] * 5


@pytest.mark.parametrize(
    ("low", "high", "places"),
    [
        (-10_000, 10_000, 2),
        (0.07, 0.29, 2),
        (41.1, 41.1, 1),
        (-0.3, 0.3, 15),
        (9.007e13, 9.007e13, 2),
    ],
)
def test_a_random_list_of_orders_fits_its_rules(low, high, places):
    limit = {"min": low, "max": high, "integer": False, "places": places}
    each = {"side": {"options": ["buy", "sell"]}, "limit": limit}
    legal = [
        {"kind": "trade", "fields": {"orders": {"min_items": 1, "max_items": 3, "each": each}}}
    ]
    request = Request(observation={}, legal=legal, rng=RNG)
    seen = set()
    for _ in range(300):
        orders = request.random_action()["orders"]
        seen.add(len(orders))
        for order in orders:
            assert order.keys() == {"side", "limit"}
            assert low <= order["limit"] <= high
            assert round(order["limit"], places) == order["limit"]
    assert seen == {1, 2, 3}


def test_a_random_move_skips_what_it_does_not_understand():
    new = {"kind": "new", "fields": {"x": {"unheard_of": 1}}}
    free = {"kind": "trade", "free": True}
    request = Request(observation={}, legal=[free, new, {"kind": "pass"}])
    assert all(request.random_action() == {"kind": "pass"} for _ in range(50))
    request = Request(observation={}, legal=[free, new], default={"kind": "trade", "orders": []})
    assert request.random_action() == {"kind": "trade", "orders": []}
    with pytest.raises(ValueError, match="needs a list of choices"):
        Request(observation={}, legal=[free]).random_action()


def test_a_random_move_uses_the_seed_of_the_bot(tmp_path):
    source = bot("def act(self, request): return request.random_action()")
    legal = (LegalAction(kind="take", fields={"count": Number(min=1, max=10**9)}),)
    lines = [hello(), act(1, legal), act(2, legal), END]
    first, again = (talk(tmp_path, source, *lines).actions for _ in range(2))
    assert first == again
    assert first[0] != first[1]


def test_numbers_are_sent_as_the_engine_wants_them(tmp_path):
    source = bot(
        """
        def act(self, request):
            return {
                "kind": "take",
                "whole": 4 / 2,
                "minus": -0.0,
                "part": 41.25,
                "large": 1e300,
                "yes": True,
                "index": Index(),
                "array": Array(),
                "pairs": ((1, 2.0), (3, None)),
            }
        """,
        before="""
        class Index:
            def __index__(self):
                return 7

        class Array:
            def tolist(self):
                return [1.0, 2.5]
        """,
    )
    done = talk(tmp_path, source, hello(), act(1), END)
    [action] = done.actions
    assert repr(action) == repr(
        {
            "kind": "take",
            "whole": 2,
            "minus": 0,
            "part": 41.25,
            "large": 1e300,
            "yes": True,
            "index": 7,
            "array": [1, 2.5],
            "pairs": [[1, 2], [3, None]],
        }
    )


NOT_MOVES = {
    "None": "act() returned None. Is a `return` missing?",
    "'take'": 'act() returned a str. A move is a dict, such as {"kind": "pass"}',
    "{'count': 1}": 'the move needs a "kind", such as {"kind": "pass"}',
    "{'kind': 5}": 'the move needs a "kind", such as {"kind": "pass"}',
    "{'kind': 'x', 'cards': [{1, 2}]}": (
        'move["cards"][0] is a set, which cannot be sent. Use a list.'
    ),
    "{'kind': 'x', 'n': object()}": 'move["n"] is an object, which cannot be sent.',
    "{'kind': 'x', 'n': float('nan')}": 'move["n"] is nan, which cannot be sent',
    "{'kind': 'x', 'n': 2**53}": 'move["n"] is outside -9007199254740991 to 9007199254740991',
    "{'kind': 'x', 3: 4}": "move has the key 3, which is not text",
    "{'kind': '\\ud800'}": 'move["kind"] has half of a surrogate pair, which is not a character',
    "deep(31)": "the move has lists or dicts more than 31 deep",
}


def test_a_move_that_cannot_be_sent_is_explained(tmp_path):
    before = f"""
def deep(count):
    value = []
    for _ in range(count - 1):
        value = [value]
    return {{"kind": "x", "value": value}}

moves = [lambda: {", lambda: ".join(NOT_MOVES)}, lambda: deep(30)]
"""
    source = bot("def act(self, request): return moves[request.id - 1]()", before=before)
    count = len(NOT_MOVES)
    done = talk(tmp_path, source, hello(), *(act(i) for i in range(1, count + 2)), END)
    assert done.errors == list(enumerate(NOT_MOVES.values(), start=1))
    assert done.log.splitlines() == [
        line
        for number, words in enumerate(NOT_MOVES.values(), start=1)
        for line in (f"Your code failed in act() in step {number * 2}.", words)
    ]
    assert done.types == ["ready", *["error"] * count, "action"]


def test_a_report_shows_only_the_code_of_the_bot(tmp_path):
    source = bot(
        """
        def act(self, request):
            try:
                self.best(request.observation["hand"])
            except IndexError as error:
                raise ValueError("no card") from error

        def best(self, hand):
            return [card for card in hand if card > 5][0]
        """
    )
    done = talk(tmp_path, source, hello(), act(1, hand=[1, 2]), END)
    log = done.log.splitlines()
    assert log[:2] == [
        "Your code failed in act() in step 2.",
        "Traceback (most recent call last):",
    ]
    assert log[-1] == "ValueError: no card"
    places = [line.split("line ")[1] for line in log if line.startswith("  File")]
    assert [place.split("in ")[1] for place in places] == ["act", "best", "act"]
    assert "    return [card for card in hand if card > 5][0]" in log
    assert "loop.py" not in done.log


def test_the_log_says_that_there_is_no_keyboard(tmp_path):
    done = talk(tmp_path, bot("def act(self, request): input()"), hello(), act(1), END)
    assert done.log.endswith(
        "run the bot with the saved\nmessages of a match: python bot.py bot0.jsonl\n"
    )


CLOCK = Clock(handshake_ms=20_000, per_move_ms=300, bank_ms=0)


@pytest.mark.parametrize("method", ["act", "events"])
def test_the_log_says_where_the_bot_was_when_its_time_was_up(tmp_path, method):
    source = bot(
        f"""
        def {method}(self, given):
            until = time.monotonic() + 1.5
            while time.monotonic() < until:
                pass  # This is line 9 or 10.
            return {{"kind": "take", "count": 1}}

        {"" if method == "act" else "def act(self, request): return {'kind': 'take', 'count': 1}"}
        """,
        before="import time",
    )
    lines = [hello(CLOCK), event(), act(1, time_ms=200, bank_ms=100), END]
    done = talk(tmp_path, source, *lines)
    assert done.types == ["ready", "action"]
    assert done.log.count("Timeout (0:00:00.300000)!") == 1
    assert f"in {method}\n" in done.log.replace("\r\n", "\n")
    assert "bot.py" in done.log


def test_a_bot_in_time_gets_no_report(tmp_path):
    source = bot(
        """
        def act(self, request):
            time.sleep(0.3)
            return {"kind": "take", "count": 1}
        """,
        before="import time",
    )
    lines = [act(number, time_ms=300, bank_ms=10_000) for number in (1, 2, 3)]
    done = talk(tmp_path, source, hello(), *lines, END)
    assert (len(done.actions), done.log) == (3, "")


def test_a_bot_can_be_run_again_from_its_saved_messages(tmp_path):
    saved = b"".join([hello(CLOCK), act(1, time_ms=1), END])
    (tmp_path / "bot0.jsonl").write_bytes(saved)
    source = bot(
        """
        def act(self, request):
            count = int(input("How many? "))
            breakpoint()
            time.sleep(0.2)
            return {"kind": "take", "count": count}
        """,
        before="import time",
    )
    done = start(tmp_path, source, "bot0.jsonl", input=b"3\np count * 111\nc\n")
    output = done.stdout.decode()
    assert "How many? " in output
    assert "333" in output
    assert '{"type":"action","id":1,"action":{"kind":"take","count":3}}' in output
    assert (done.returncode, done.stderr) == (0, b"")


@pytest.mark.parametrize(
    ("content", "words"),
    [(None, "cannot be read"), (b"", "does not hold"), (b'{"a": 1}\n', "does not hold")],
)
def test_a_wrong_file_is_explained(tmp_path, content, words):
    if content is not None:
        (tmp_path / "bot0.jsonl").write_bytes(content)
    done = start(tmp_path, bot(TAKE_ONE), "bot0.jsonl", input=b"")
    assert done.returncode == 1
    assert done.stderr.decode().startswith(f"bot0.jsonl {words}")


def test_a_bot_started_by_hand_explains_itself(tmp_path):
    if sys.platform == "win32":
        keyboard = subprocess.DEVNULL  # Windows says that this is a terminal.
    else:
        import pty  # noqa: PLC0415  # reason: Windows does not have it

        _, keyboard = pty.openpty()
    done = start(tmp_path, bot(TAKE_ONE), stdin=keyboard)
    if sys.platform != "win32":
        os.close(keyboard)
    assert done.returncode == 1
    assert b"ergodiac match GAME bot.py" in done.stderr
    assert done.stdout == b""
