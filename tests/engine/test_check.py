"""The game checker, with games for the parts that are easy to get wrong."""

import importlib
import random
import subprocess
import sys
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any, cast

import pytest
import take_stones
from take_stones import TakeStones

from ergodiac.core.boundary import ConfigError
from ergodiac.core.env import (
    Action,
    Environment,
    LegalAction,
    NoConfig,
    Outcome,
    Properties,
    Turn,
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
from ergodiac.core.replay import DrawRecord
from ergodiac.core.rng import Rng
from ergodiac.core.seeds import GameSeed
from ergodiac.engine.check import CODES, Report, check_game
from ergodiac.engine.check.choose import Chooser, listed_action, mutate
from ergodiac.engine.check.draws import Change, changed_rng, options


class HighCard(Environment[NoConfig]):
    """Each player has a hidden card, and learns it only when it is their turn to bet.

    It is a correct game with everything that is easy to accuse wrongly. The state shows players
    their own card before their turn, and the players act one after another.
    """

    properties = Properties(name="high_card", rules_version=3, min_players=2, max_players=3)

    def setup(self) -> None:
        deck = list(range(10))
        self.rng.stream("deck").shuffle(deck)
        self.cards = deck[: self.players]
        self.deck = deck[self.players :]
        self.bets: list[int] = []
        self.out: set[int] = set()
        self.turn = 0
        self.rounds = 0

    def to_act(self) -> Mapping[int, str]:
        return {self.turn: "bet"}

    def observe(self, seat: int) -> dict[str, object]:
        return {"card": self.cards[seat], "bets": self.bets, "round": self.rounds}

    def legal(self, seat: int) -> list[LegalAction]:
        return [allow("bet", amount=integer(0, 4, step=2))]

    def apply(self, turn: Turn) -> None:
        self.out |= turn.forfeits
        amount = turn.actions[self.turn]["amount"] if self.turn in turn.actions else -1
        self.bets.append(amount)
        self.emit("bet_made", {"player": self.turn, "amount": amount})
        self.next_turn()
        if self.is_over():
            self.emit("showdown", {"cards": self.cards})

    def next_turn(self) -> None:
        for _ in range(self.players):
            self.turn = (self.turn + 1) % self.players
            self.rounds += self.turn == 0
            if self.turn not in self.out:
                return

    def is_over(self) -> bool:
        return self.rounds >= 4 or len(self.out) == self.players

    def outcome(self) -> Outcome:
        return Outcome(scores=tuple(self.cards), reason="showdown")

    def state(self) -> dict[str, object]:
        cards: list[object] = [*self.cards]
        if not self.is_over():
            cards = [hidden(card, [seat]) for seat, card in enumerate(self.cards)]
        return {
            "cards": cards,
            "deck": hidden(self.deck, []),
            "bets": self.bets,
            "turn": self.turn,
            "round": self.rounds,
        }


class CardInDefault(HighCard):
    """Players learn their own card only from their default action. This is correct."""

    def observe(self, seat: int) -> dict[str, object]:
        return {"bets": self.bets, "round": self.rounds}

    def legal(self, seat: int) -> list[LegalAction]:
        return [allow("bet", amount=integer(0, 9))]

    def default_action(self, seat: int) -> dict[str, object]:
        return {"kind": "bet", "amount": self.cards[seat]}


class LateLeak(HighCard):
    """Tells the players the next card of the deck, but only in the third round."""

    def observe(self, seat: int) -> dict[str, object]:
        seen = super().observe(seat)
        return seen | {"next": self.deck[0]} if self.rounds == 2 else seen


class LeakyRule(HighCard):
    """The legal bets depend on the other player's card."""

    def legal(self, seat: int) -> list[LegalAction]:
        return [allow("bet", amount=integer(0, 1 + (self.cards[seat - 1] > 4)))]


class LeakyEvent(HighCard):
    """An event for everybody holds a card that is still hidden."""

    def apply(self, turn: Turn) -> None:
        super().apply(turn)
        if self.rounds < 4:
            self.emit("glimpse", {"card": self.deck[-1]})


class HiddenEvent(HighCard):
    """The same event, but the card is marked. This is correct."""

    def apply(self, turn: Turn) -> None:
        super().apply(turn)
        if self.rounds < 4:
            self.emit("glimpse", {"card": hidden(self.deck[-1], [])})


class ForgottenMarker(HighCard):
    """The state shows the deck to everybody."""

    def state(self) -> dict[str, object]:
        return super().state() | {"deck": self.deck}


class SilentEnd(HighCard):
    """The last state shows every card, and nothing told the players."""

    def apply(self, turn: Turn) -> None:
        self.out |= turn.forfeits
        self.bets.append(0)
        self.next_turn()


class Orders(Environment[NoConfig]):
    """A free rule: a list of numbers up to three. Everything is checked."""

    properties = Properties(name="orders", rules_version=1, min_players=1, max_players=1)

    def setup(self) -> None:
        self.total = 0
        self.turns = 0

    def to_act(self) -> dict[int, str]:
        return {0: "order"}

    def observe(self, seat: int) -> dict[str, object]:
        return {"total": self.total}

    def legal(self, seat: int) -> list[LegalAction]:
        return [allow_any("orders")]

    def default_action(self, seat: int) -> dict[str, object] | None:
        return {"kind": "orders", "orders": [1]}

    def refuse(self, seat: int, action: Action) -> str | None:
        orders = action.get("orders")
        if not isinstance(orders, list) or not all(type(n) is int and 0 <= n <= 3 for n in orders):
            return "orders must be a list of numbers from 0 to 3"
        return None

    def apply(self, turn: Turn) -> None:
        self.turns = 9 if turn.forfeits else self.turns + 1
        for action in turn.actions.values():
            self.total += sum(action["orders"])

    def is_over(self) -> bool:
        return self.turns >= 6

    def outcome(self) -> Outcome:
        return Outcome(scores=(self.total,), reason="done")

    def state(self) -> dict[str, object]:
        return {"total": self.total}


class Basket(Orders):
    """The same as a list of objects, which the checker can make without an example."""

    def legal(self, seat: int) -> list[LegalAction]:
        return [allow("orders", orders=list_of(at_most=4, n=integer(0, 3), price=decimal(0, 1)))]

    def default_action(self, seat: int) -> dict[str, object] | None:
        return {"kind": "orders", "orders": []}

    def apply(self, turn: Turn) -> None:
        self.turns = 9 if turn.forfeits else self.turns + 1
        for action in turn.actions.values():
            self.total += sum(self.cents(order) for order in action["orders"])

    def cents(self, order: dict[str, Any]) -> int:
        return order["n"] * round(order["price"] * 100)


class NoSmallPrice(Basket):
    """Fails at a price with two decimals, which the rule allows."""

    def cents(self, order: dict[str, Any]) -> int:
        tenths = order["price"] * 10
        if abs(tenths - round(tenths)) > 1e-6:
            message = "this price is not a multiple of 0.1"
            raise ValueError(message)
        return super().cents(order)


class OnlyDefault(Orders):
    """Accepts nothing except the default action."""

    def refuse(self, seat: int, action: Action) -> str | None:
        return None if action == self.default_action(seat) else "wrong"


class CarelessOrders(Orders):
    """Looks inside the list before it checks what is in it."""

    def refuse(self, seat: int, action: Action) -> str | None:
        orders = action.get("orders")
        if not isinstance(orders, list) or any(n < 0 for n in orders):
            return "orders must be a list of numbers"
        return None


class SetOrder(Orders):
    """Loops over a set of texts, whose order is different in each process."""

    def state(self) -> dict[str, object]:
        return {"total": self.total, "names": list({"red", "green", "blue", "white"})}


class Impatient(Orders):
    """Counts its questions."""

    def observe(self, seat: int) -> dict[str, object]:
        self.total += 1
        return {"total": self.total}


class SharedTotal(Orders):
    """Keeps the total in a class attribute, and resets it at the start."""

    kept: list[int] = []  # noqa: RUF012  # reason: this mistake is what the checker must find

    def setup(self) -> None:
        super().setup()
        self.kept.clear()

    def apply(self, turn: Turn) -> None:
        super().apply(turn)
        self.kept.append(1)

    def state(self) -> dict[str, object]:
        return {"moves": len(self.kept)}


class Random(Orders):
    """Uses Python's own random numbers."""

    def apply(self, turn: Turn) -> None:
        super().apply(turn)
        self.total += random.randint(0, 1000)  # noqa: S311  # reason: this mistake is what the checker must find


class Broken(TakeStones):
    """Has two mistakes: it cannot take three stones, and it has no result before the end."""

    def apply(self, turn: Turn) -> None:
        for action in turn.actions.values():
            if action["count"] == 3:
                message = "three is too many"
                raise ValueError(message)
        super().apply(turn)

    def outcome(self) -> Outcome:
        # Not an assert, because pytest would put the address of the game into its message.
        if self.winner is None:
            message = "nobody has won"
            raise ValueError(message)
        return super().outcome()


def codes(report: Report) -> set[str]:
    return {finding.code for finding in report.findings}


@pytest.fixture(scope="module", autouse=True)
def _no_time_limit() -> Iterator[None]:
    """Let each check play all its matches, however slow or busy the computer is."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("ergodiac.engine.check.search._MOST_SECONDS", 3600.0)
        yield


@pytest.fixture(scope="module")
def stones() -> Report:
    return check_game(TakeStones)


def test_a_correct_game_passes(stones: Report):
    assert stones.passed, str(stones)
    assert stones.game == "take_stones"
    assert not stones.findings
    assert stones.counted.keys() == CODES.keys()
    assert stones.counted["answers"] == 100
    assert stones.counted["ends"] >= 100
    assert stones.slowest_ms > 0
    assert stones.largest_bytes > 100
    # It hides nothing and has no free rules, so these have nothing to test, and say so.
    assert stones.not_tested.keys() == {"refuse", "secrets", "markers"}


@pytest.mark.parametrize("game", [HighCard, HiddenEvent, CardInDefault])
def test_a_players_own_card_is_not_a_leak(game: type[HighCard]):
    report = check_game(game, matches=25)
    assert report.passed, str(report)
    assert report.counted["secrets"] > 12
    assert report.counted["markers"] > 12


@pytest.mark.parametrize("game", [LateLeak, LeakyRule, LeakyEvent])
def test_a_leak_is_found(game: type[HighCard]):
    report = check_game(game, matches=25, shorten=30)
    assert codes(report) == {"secrets"}, str(report)
    (finding,) = report.findings
    assert finding.steps is not None
    assert "change the shuffle in the stream 'deck'" in finding.steps.note


def test_a_leak_of_an_action_is_found():
    class OpenBids(HighCard):
        """The bets are secret by the state, but the next player sees them."""

        def apply(self, turn: Turn) -> None:
            self.out |= turn.forfeits
            amount = turn.actions[self.turn]["amount"] if self.turn in turn.actions else -1
            self.bets.append(amount)
            self.next_turn()
            if self.is_over():
                self.emit("showdown", {"cards": self.cards, "bets": self.bets})

        def state(self) -> dict[str, object]:
            state = super().state()
            return state if self.is_over() else state | {"bets": hidden(self.bets, [])}

    report = check_game(OpenBids, matches=25, shorten=30)
    assert codes(report) == {"secrets"}, str(report)
    (finding,) = report.findings
    assert finding.steps is not None
    assert "in one of two matches, player" in finding.steps.note


def test_a_late_leak_has_the_steps_that_lead_to_it():
    (finding,) = check_game(LateLeak, matches=25, shorten=60).findings
    assert finding.steps is not None
    assert finding.steps.players == 2
    assert len(finding.steps.replies) == 4


@pytest.mark.parametrize("game", [ForgottenMarker, SilentEnd])
def test_a_state_that_shows_too_much_is_found(game: type[HighCard]):
    report = check_game(game, matches=25, shorten=0)
    assert codes(report) == {"markers"}, str(report)


def test_a_free_rule_that_checks_everything_passes():
    report = check_game(Orders, matches=25)
    assert report.passed, str(report)
    assert report.counted["refuse"] > 100
    assert report.counted["legal"] == 0


@pytest.mark.parametrize(
    ("game", "code"),
    [
        (CarelessOrders, "refuse"),
        (SetOrder, "repeatable"),
        (Random, "repeatable"),
        (Impatient, "questions"),
        (SharedTotal, "separate"),
    ],
)
def test_a_mistake_is_found(game: type[Orders], code: str):
    report = check_game(game, matches=25, shorten=0)
    assert code in codes(report), str(report)
    assert not report.passed


def test_a_game_that_handles_faults_gets_every_fault():
    seen: set[str] = set()

    class Lenient(HighCard):
        """A bot that fails bets nothing, and plays on."""

        properties = HighCard.properties.model_copy(update={"handles_faults": True})

        def apply(self, turn: Turn) -> None:
            seen.update(turn.faults.values())
            super().apply(turn)

    report = check_game(Lenient, matches=25)
    assert not report.findings, str(report)
    assert seen == {"timeout", "invalid", "error", "crash", "protocol", "limit_exceeded"}


def test_a_list_of_objects_needs_no_examples():
    report = check_game(Basket, matches=25)
    assert report.passed, str(report)
    assert "refuse" in report.not_tested  # There is no free rule.
    report = check_game(NoSmallPrice, matches=25, shorten=0)
    assert "legal" in codes(report), str(report)


def test_one_failure_does_not_hide_another():
    report = check_game(Broken, matches=25)
    assert codes(report) >= {"answers", "legal", "score"}, str(report)
    legal = next(finding for finding in report.findings if finding.code == "legal")
    assert legal.steps is not None
    # The shortest match: the first player takes three stones.
    ((reply,),) = legal.steps.replies
    assert reply.action == {"kind": "take", "count": 3}


def test_the_same_call_gives_the_same_report():
    assert check_game(Broken, matches=30, seed=5) == check_game(Broken, matches=30, seed=5)
    assert check_game(HighCard, matches=30) == check_game(HighCard, matches=30)


def test_changed_actions_do_not_depend_on_earlier_ones():
    action = {"kind": "ship", "orders": [], "note": {}}

    def changed() -> list[object]:
        chooser = Chooser(random.Random(1).randrange, budget=0)  # noqa: S311  # reason: only a test uses it
        return [mutate(action, {}, chooser) for _ in range(3000)]

    assert changed() == changed()


def test_the_report_says_what_was_tested(stones: Report):
    text = str(stones)
    assert "take_stones, rules version 1: passed" in text
    assert "tested on 100 matches" in text
    assert "not tested: every rule lists its choices" in text
    for word in ("proved", "proven", "verified", "guarantee"):
        assert word not in text.lower()


def test_the_report_says_how_to_repeat_a_failure():
    text = str(check_game(Broken, matches=30))
    assert "FAILED" in text
    assert "GameSeed(" in text
    assert 'step 1: player 0 sends {"kind": "take", "count": 3}' in text or "player 1 sends" in text


def test_a_class_that_a_new_process_cannot_find_is_not_tested_there():
    class Local(TakeStones):
        pass

    report = check_game(Local, matches=20)
    assert report.passed, str(report)
    assert "new process" in report.not_tested["repeatable"]
    assert "Not tested: the part in a new process" in str(report)


def test_a_module_that_only_loads_here_is_not_a_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    source = Path(take_stones.__file__).read_text("utf-8")
    _ = (tmp_path / "needs_a_file.py").write_text(f"open('table.txt').close()\n{source}", "utf-8")
    (tmp_path / "table.txt").touch()
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(tmp_path)
    game = importlib.import_module("needs_a_file").TakeStones
    report = check_game(game, matches=10)
    assert not report.findings
    assert not report.passed
    assert "FileNotFoundError" in report.not_tested["repeatable"]


def test_a_check_that_tested_nothing_is_not_a_pass():
    class NoSafeAction(Orders):
        """Accepts only an action that nobody could guess, and has no default."""

        def default_action(self, seat: int) -> None:
            return None

        def refuse(self, seat: int, action: Action) -> str | None:
            return None if action.get("password") == "aGqw81" else "wrong"

    report = check_game(NoSafeAction, matches=20)
    assert not report.findings
    assert not report.passed
    assert "no legal action was found" in report.not_tested["ends"]


def test_an_unfinished_class_gets_a_report():
    class Unfinished(TakeStones):
        properties: Any = None

    report = check_game(Unfinished)
    assert codes(report) == {"answers"}
    assert not report.passed
    assert "properties" in str(report)


def test_wrong_arguments_are_refused():
    with pytest.raises(ConfigError):
        check_game(TakeStones, {"stones": -1})
    for value in (float("nan"), 2**60, {1, 2}, object()):
        with pytest.raises(ConfigError):
            check_game(TakeStones, {"stones": value})
    with pytest.raises(ValueError, match="matches"):
        check_game(TakeStones, matches=0)
    with pytest.raises(ValueError, match="an example"):
        check_game(Orders, examples=[{"orders": [1]}])


def test_a_free_rule_needs_an_action_besides_the_default():
    class Password(Orders):
        """The names of the fields cannot be guessed, and the default says nothing about them."""

        def default_action(self, seat: int) -> dict[str, object] | None:
            return {"kind": "orders"}

        def refuse(self, seat: int, action: Action) -> str | None:
            if action.keys() == {"kind"} or action == {"kind": "orders", "password": "aGqw81"}:
                return None
            return "wrong"

        def apply(self, turn: Turn) -> None:
            self.turns = 9 if turn.forfeits else self.turns + 1

    report = check_game(Password, matches=20)
    assert not report.findings
    assert not report.passed
    assert "examples=" in report.not_tested["refuse"]
    # The default action with its fields in another order is still the default action.
    same = [{"orders": [1], "kind": "orders"}]
    assert not check_game(OnlyDefault, matches=20, examples=same).passed
    found = check_game(Password, matches=20, examples=[{"kind": "orders", "password": "aGqw81"}])
    assert found.passed, str(found)


def test_a_missing_hypothesis_is_explained():
    code = "import sys; sys.modules['hypothesis'] = None; import ergodiac.engine.check"
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert run.returncode == 1
    assert 'pip install "ergodiac-engine[check]"' in run.stderr


def draw_some(rng: Rng) -> list[object]:
    stream = rng.stream("a")
    cards = list("abcdef")
    stream.shuffle(cards)
    return [
        cards,
        stream.randint(1, 6),
        stream.choice("xyz"),
        stream.sample("abcdef", 2),
        rng.stream("b").random(),
    ]


@pytest.mark.parametrize("changed", range(5))
def test_one_draw_changes_and_the_others_do_not(changed: int):
    seed = GameSeed("ab" * 32)
    real = Rng(seed)
    expected = draw_some(real)
    record = real.take_record()
    for pick in range(20):
        rng = changed_rng(seed, Change(changed, pick, pick // 3))
        values = draw_some(rng)
        same = [new == old for new, old in zip(values, expected, strict=True)]
        assert same == [i != changed for i in range(5)]
        new = rng.take_record()
        assert [draw.args for draw in new] == [draw.args for draw in record]
        assert [a == b for a, b in zip(new, record, strict=True)] == same
        assert set("abcdef") == set(cast("list[str]", values[0]))


def test_a_draw_with_one_possible_value_is_not_changed():
    for op, args in (("shuffle", (1,)), ("randint", (3, 3)), ("choice", (1,)), ("sample", (5, 0))):
        assert options(DrawRecord(stream="a", op=op, args=args, value=0)) == 0


def test_the_actions_cover_decimals_and_lists_of_objects():
    rng = random.Random(1)  # noqa: S311  # reason: seeded generator for test data
    chooser = Chooser(rng.randrange, budget=0)
    rule = allow(
        "trade",
        price=decimal(-1, 1.5),
        fine=decimal(0, 9, places=15),
        orders=list_of(at_least=1, at_most=3, side=one_of(["buy", "sell"]), limit=decimal(0, 1)),
        many=list_of(at_most=1000, n=integer(0, 1)),
    )
    actions = [listed_action(rule, chooser) for _ in range(500)]
    assert all(rule.problem(action) is None for action in actions)
    prices = {str(action["price"]) for action in actions}
    assert {"-1", "1.5", "0", "1"} <= prices
    assert len(prices) > 80
    orders = [cast("list[dict[str, Any]]", action["orders"]) for action in actions]
    assert {len(items) for items in orders} == {1, 2, 3}
    assert {item["side"] for items in orders for item in items} == {"buy", "sell"}
    longest = max(len(cast("list[Any]", action["many"])) for action in actions)
    assert 20 < longest < 1000


def test_a_chosen_number_stays_within_its_limits():
    rng = random.Random(1)  # noqa: S311  # reason: seeded generator for test data
    chooser = Chooser(rng.randrange, budget=0)
    # A value between these two ends can come out a little beyond them.
    one = allow("a", x=number(0.29, 0.29))
    assert all(listed_action(one, chooser)["x"] == 0.29 for _ in range(5000))
    # 0.29 * 100 is a little less than 29.
    cents = allow("a", x=decimal(0.29, 0.58))
    found = {str(listed_action(cents, chooser)["x"]) for _ in range(3000)}
    assert found == {str(n / 100) for n in range(29, 59)}


@pytest.mark.parametrize("places", range(1, 16))
def test_the_largest_decimals_can_be_chosen(places: int):
    rng = random.Random(places)  # noqa: S311  # reason: seeded generator for test data
    chooser = Chooser(rng.randrange, budget=0)
    most = (2**53 - 1) / 10**places
    for low in (-most, most - most / 2**50):
        rule = allow("a", x=decimal(round(low, places), most, places=places))
        actions = [listed_action(rule, chooser) for _ in range(300)]
        assert all(rule.problem(action) is None for action in actions)


def test_the_actions_cover_a_rule():
    rng = random.Random(1)  # noqa: S311  # reason: seeded generator for test data
    chooser = Chooser(rng.randrange, budget=0)
    rule = allow(
        "all",
        step=integer(1, 8, step=3),
        part=number(0, 2.5),
        card=one_of([[1, 2], "x", None]),
        some=some_of("abcd", at_least=1, at_most=3),
        many=some_of("ab", at_least=0, at_most=5, repeats=True),
        none=some_of([], at_most=2),
    )
    actions = [listed_action(rule, chooser) for _ in range(500)]
    assert all(rule.problem(action) is None for action in actions)
    assert {str(action["step"]) for action in actions} == {"1", "4", "7"}
    parts = {str(action["part"]) for action in actions}
    assert {"0", "2.5", "1", "2"} <= parts
    assert len(parts) > 50
    assert len({str(action["card"]) for action in actions}) == 3

    def lengths(name: str) -> set[int]:
        lists = [action[name] for action in actions]
        return {len(items) for items in lists if isinstance(items, Sequence)}

    assert lengths("some") == {1, 2, 3}
    assert lengths("many") == {0, 1, 2, 3, 4, 5}
    assert lengths("none") == {0}
