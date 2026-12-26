"""The guide for authors of games: its code is what we ship, and it works."""

import ast
import contextlib
import io
import re
from pathlib import Path
from typing import Any

import pytest
import take_stones

from ergodiac.core.boundary import Reply
from ergodiac.core.env import (
    Action,
    Environment,
    NoConfig,
    Outcome,
    Properties,
    allow,
    allow_any,
    decimal,
    hidden,
    integer,
    list_of,
    number,
    one_of,
    some_of,
)
from ergodiac.core.env.choices import simplest
from ergodiac.core.legal import LegalAction, violation
from ergodiac.core.local import connect
from ergodiac.core.rng import Rng
from ergodiac.core.seeds import MasterSeed

ROOT = Path(__file__).parents[2]
GUIDE = (ROOT / "docs/writing-a-game.md").read_text(encoding="utf-8")
SNIPPETS = re.findall(r"^```python\n(.*?)^```$", GUIDE, re.MULTILINE | re.DOTALL)
SEED = MasterSeed("ab" * 32).game_seed()


def snippet(start: str) -> str:
    [found] = [code for code in SNIPPETS if code.startswith(start)]
    return found


def test_the_whole_game_is_the_example():
    example = (ROOT / "examples/take_stones.py").read_text(encoding="utf-8")
    docstring = ast.parse(example).body[0]
    assert docstring.end_lineno is not None
    code = "".join(example.splitlines(keepends=True)[docstring.end_lineno :])
    assert SNIPPETS[0].strip() == code.strip()


@pytest.mark.parametrize("code", SNIPPETS)
def test_every_snippet_compiles(code):
    _ = compile(code, "guide", "exec")


class Cards(Environment[NoConfig]):
    """A small game that is made of the guide's snippets."""

    properties = Properties(name="cards", rules_version=1, min_players=2, max_players=2)

    def setup(self):
        names = {"self": self}
        exec(snippet("deck = "), names)  # noqa: S102  # reason: the code is in our own guide
        exec(snippet("self.emit("), names)  # noqa: S102  # reason: the code is in our own guide
        deck = names["deck"]
        assert isinstance(deck, list)
        self.hands, self.deck, self.pile = [deck[:5], deck[5:10]], deck[10:], []
        self.roll = names["roll"]
        self.done = False

    def to_act(self):
        return {0: "orders"}

    def observe(self, seat):
        return {"hand": self.hands[seat]}

    def legal(self, seat):
        return [allow_any("orders")]

    def apply(self, turn):
        self.done = True

    def is_over(self):
        return self.done

    def outcome(self):
        return eval(snippet("Outcome("))  # noqa: S307  # reason: the code is in our own guide

    def state(self):
        return {}

    def refuse(self, seat, action):
        return None


def methods(*starts: str) -> dict[str, Any]:
    names: dict[str, Any] = {"hidden": hidden, "Action": Action}
    for start in starts:
        exec(snippet(start), names)  # noqa: S102  # reason: the code is in our own guide
    return {name: names[name] for name in ("state", "default_action", "refuse")}


def test_the_snippets_work_in_a_game():
    game = type("Game", (Cards,), methods("def state(", "def default_action("))
    host = connect(game)
    position = host.start(2, SEED)
    assert [event.kind for event in position.events] == ["bid_made", "card_peeked"]
    assert [draw.op for draw in position.draws] == ["shuffle", "randint"]
    assert position.state["pile"] == []
    refused = host.problem(0, {"kind": "orders"})
    assert refused is not None
    assert refused.reason == "give a list of orders, and nothing else"
    assert host.problem(0, {"kind": "orders", "orders": []}) is None
    end = host.step([Reply(seat=0, action={"kind": "orders", "orders": []})])
    assert end.outcome == Outcome(scores=(3, -1), reason="all_rounds_played")


def test_the_way_to_try_a_game_works():
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        exec(snippet("from ergodiac.core.boundary"), vars(take_stones).copy())  # noqa: S102  # reason: the code is in our own guide
    assert "last_stone" in out.getvalue()


def test_the_test_in_the_guide_passes():
    names = vars(take_stones).copy()
    exec(snippet("from ergodiac.core.env import Turn"), names)  # noqa: S102  # reason: the code is in our own guide
    names["test_taking_the_last_stone_wins"]()


def test_the_way_to_check_a_game_works():
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        exec(snippet("from ergodiac.engine.check"), vars(take_stones).copy())  # noqa: S102  # reason: the code is in our own guide
    assert "take_stones, rules version 1: passed" in out.getvalue()


def test_the_examples_in_the_table_of_rules_are_true():
    names = {
        "allow": allow,
        "allow_any": allow_any,
        "decimal": decimal,
        "integer": integer,
        "list_of": list_of,
        "number": number,
        "one_of": one_of,
        "some_of": some_of,
        "hand": [1, 2, 3],
    }
    rows = re.findall(r"^\| `(allow.*?)` \| (.*?) \|$", GUIDE, re.MULTILINE)
    assert len(rows) == 9
    for code, text in rows:
        rule = eval(code, names)  # noqa: S307  # reason: the code is in our own guide
        shown = re.search(r"`(\{.*\})`", text)
        if shown:
            assert rule.problem(ast.literal_eval(shown[1])) is None


def test_the_list_of_orders_in_the_guide_is_explained_as_it_says():
    names: dict[str, Any] = {"LegalAction": LegalAction, "allow": allow, "decimal": decimal}
    names |= {"integer": integer, "list_of": list_of, "one_of": one_of}
    exec(snippet("def legal("), names)  # noqa: S102  # reason: the code is in our own guide
    legal = names["legal"](None, 0)
    order = {"side": "buy", "quantity": 3, "limit": 41.255}
    found = violation({"kind": "trade", "orders": [order]}, legal)
    assert found is not None
    assert f"such as `{found.reason}`" in GUIDE
    assert simplest(legal) == {"kind": "trade", "orders": []}


def test_a_stream_has_the_methods_that_the_guide_names():
    stream = Rng(SEED).stream("deck")
    assert 0 <= stream.random() < 1
    assert stream.choice([7]) == 7
    assert sorted(stream.sample([1, 2], 2)) == [1, 2]
