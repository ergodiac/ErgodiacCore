"""The rules of `specs/match/README.md`, with scripted bots."""

import io
import json
from dataclasses import dataclass, replace
from typing import Any, ClassVar

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from kuhn_poker import KuhnPoker
from power_market import PowerMarket
from scripted import MS, Scripted, ScriptedBot, act, good
from sealed_bid import SealedBid
from take_stones import TakeStones

from ergodiac.core.boundary import Host
from ergodiac.core.clock import Clock
from ergodiac.core.env import (
    Environment,
    NoConfig,
    Outcome,
    Properties,
    Turn,
    allow,
    allow_any,
    hidden,
    integer,
)
from ergodiac.core.local import GameSide, connect
from ergodiac.core.messages import EventItem
from ergodiac.core.replay import Replay
from ergodiac.core.replay_file import read_replay
from ergodiac.core.seeds import MasterSeed
from ergodiac.engine.match import (
    BotVersion,
    MatchReport,
    MatchSettings,
    RerunError,
    play_again,
    play_match,
)
from ergodiac.engine.match.player import Player
from ergodiac.engine.supervisor import Fact, Protections

SEED = MasterSeed("5a" * 32)
CLOCK = Clock(handshake_ms=1000, per_move_ms=100, bank_ms=0)


class Kept(io.BytesIO):
    data = b""

    def close(self) -> None:
        if not self.closed:
            self.data = self.getvalue()
        super().close()


@dataclass
class Played:
    report: MatchReport
    replay: Replay
    world: Scripted

    @property
    def result(self):
        return self.report.result

    @property
    def outcome(self) -> Outcome:
        assert self.result.outcome is not None
        return self.result.outcome

    def statuses(self, seat: int = 0) -> list[str]:
        """What became of each request of a player."""
        found = [a for step in self.replay.steps for a in step.actions if a.seat == seat]
        assert [a.request_id for a in found] == list(range(1, len(found) + 1))
        return [a.status if a.status != "forfeit" else f"forfeit:{a.code}" for a in found]

    def got(self, seat: int, kind: str) -> list[dict[str, Any]]:
        return [message for message in self.world.bots[seat].got if message["type"] == kind]

    def notices(self, seat: int = 0) -> list[dict[str, Any]]:
        events = [event for message in self.got(seat, "event") for event in message["events"]]
        return [event["payload"] for event in events if event["kind"] == "ergodiac.invalid"]


def play(game: Any, *bots: Any, config: Any = None, about: Any = None, **changes: Any) -> Played:
    """Play a match, and check what must hold for every one."""
    if about:
        game = type(
            game.__name__, (game,), {"properties": game.properties.model_copy(update=about)}
        )
    world = Scripted(*bots)
    versions = tuple(
        BotVersion(name=f"bot{seat}", version_hash="0" * 64) for seat in range(len(bots))
    )
    options = MatchSettings(
        match_id="m", game_version="1", bots=versions, clock=changes.pop("clock", CLOCK), **changes
    )
    file = Kept()
    report = play_match(options, connect(game, config), world, file, seed=SEED)
    replay = read_replay(io.BytesIO(file.data))
    assert (replay.verdict, world.stopped) == ("complete", True)
    assert replay.result == report.result
    assert replay.seeds is not None
    assert replay.seeds.master_seed == SEED.hex
    assert play_again(replay, connect(game, config)) is None
    return Played(report, replay, world)


class Turns(Environment[NoConfig]):
    """Everybody is asked in every step, and the game only writes down what it is told."""

    properties = Properties(
        name="turns", rules_version=1, min_players=1, max_players=20, max_steps=12
    )
    seen: ClassVar[list[Turn]] = []

    def setup(self) -> None:
        self.out: set[int] = set()
        self.turns = 0
        Turns.seen = []  # Playing the match again fills it too, and must find the same.

    def to_act(self):
        return {seat: "go" for seat in range(self.players) if seat not in self.out}

    def observe(self, seat):
        return {"turn": self.turns}

    def legal(self, seat):
        return [allow("go", n=integer(0, 5))]

    def apply(self, turn):
        self.seen.append(turn)
        self.turns += 1
        self.out |= turn.forfeits
        self.emit("turn", {"number": self.turns, "secret": hidden(self.turns, [0])})

    def is_over(self):
        return len(self.out) == self.players

    def outcome(self):
        return Outcome(
            scores=tuple(float(-(s in self.out)) for s in range(self.players)), reason="done"
        )

    def state(self):
        return {"turns": self.turns, "out": sorted(self.out)}


def slow(costs: dict[int, float], usual: float = 1, before: tuple[Any, ...] = ()):
    """A bot that needs so many milliseconds for some requests."""

    def script(message):
        if message["type"] == "hello":
            yield 1, {"type": "ready"}
        elif message["type"] == "act":
            for line in before:
                yield 0, line
            yield costs.get(message["id"], usual), act(message)

    return script


def failed(message: dict[str, Any], text: str = "IndexError: no such card") -> dict[str, Any]:
    """What a bot sends when its code fails on a request."""
    return {"type": "error", "id": message["id"], "message": text}


def says(answers: dict[int, Any]):
    """A bot that writes something else for some requests. A list holds several lines."""

    def script(message):
        if message["type"] == "act" and message["id"] in answers:
            for line in answers[message["id"]]:
                yield 1, line(message) if callable(line) else line
        else:
            yield from good(message)

    return script


# Whole matches.


@pytest.mark.parametrize(
    ("game", "players"), [(TakeStones, 2), (KuhnPoker, 2), (SealedBid, 2), (PowerMarket, 1)]
)
def test_an_example_is_played_to_its_end(game, players):
    trade = {"kind": "trade", "orders": []}
    market = game is PowerMarket
    bot = says({n: [lambda m: act(m, action=trade)] for n in range(1, 100)}) if market else good
    played = play(game, *[bot] * players)
    assert (played.result.status, played.result.faults) == ("completed", ())
    assert played.replay.steps[-1].over
    for seat in range(players):
        assert set(played.statuses(seat)) == {"ok"}
        [end] = played.got(seat, "end")
        assert end["score"] == played.outcome.scores[seat]
        assert not end["forfeited"]
        assert played.world.bots[seat].got[-1] is end


def test_hello_says_what_the_bot_needs():
    played = play(Turns, good, good, observation="complete")
    first, second = (played.got(seat, "hello")[0] for seat in (0, 1))
    assert first["seed"] == SEED.bot_seed(0) != second["seed"]
    assert (first["seat"], second["seat"], first["players"]) == (0, 1, 2)
    assert (first["paused"], first["max_steps"], first["higher_score_wins"]) == (True, 12, True)
    assert played.got(0, "event") == []


@given(st.data())
@settings(max_examples=60, deadline=None)
def test_whatever_bots_do_the_match_ends_and_can_be_played_again(data):
    written = st.sampled_from(
        [
            *["good", "good", "good", b"rubbish", "too_long", "exited", "limit_exceeded"],
            *["late", "twice", "early", "illegal"],
            *[b'{"type":"ready"}', b'{"type":"error","message":"no"}'],
        ]
    )

    def bot(message):
        if message["type"] == "hello":
            yield 1, {"type": "ready"}
        if message["type"] != "act":
            return
        for choice in data.draw(st.lists(written, max_size=3)):
            answers = {
                "good": [(1, act(message))],
                "late": [(150, act(message))],
                "twice": [(1, act(message))] * 2,
                "early": [(1, act(message, id=message["id"] + 1))],
                "illegal": [(1, act(message, action={"kind": "fly"}))],
            }
            yield from answers.get(choice, [(1, choice)])

    game = data.draw(st.sampled_from([Turns, KuhnPoker, SealedBid]))
    faults = data.draw(st.booleans()) and game is Turns
    played = play(game, bot, bot, about={"handles_faults": faults})
    assert played.result.status == "completed"
    assert played.world.time < 1_000_000 * MS


# Starting.


def starts(*lines):
    def script(message):
        if message["type"] == "hello":
            yield from lines
        else:
            yield from good(message)

    return script


READY = {"type": "ready", "name": "me"}


@pytest.mark.parametrize(
    ("lines", "code"),
    [
        ([], "timeout"),
        ([(1001, READY)], "timeout"),
        ([(1, "exited")], "crash"),
        ([(1, "not_started")], "crash"),
        ([(1, {"type": "error", "message": "no"}), (1, READY)], "crash"),
        ([(1, {"type": "error", "id": 1, "message": "no"}), (1, READY)], "crash"),
        ([(1, b"x"), (1, "limit_exceeded")], "limit_exceeded"),
        ([(1, {"type": "action", "id": 1, "action": {"kind": "go"}})], "timeout"),
    ],
)
def test_a_bot_that_does_not_start_calls_the_match_off(lines, code):
    played = play(Turns, good, starts(*lines), starts((1, "exited")))
    faults = [(fault.seat, fault.code, fault.step) for fault in played.result.faults]
    assert faults == [(1, code, None), (2, "crash", None)]
    assert (played.result.status, played.result.outcome) == ("void", None)
    assert played.replay.steps == ()
    assert played.got(0, "end") == []


@pytest.mark.parametrize("before", [[(1, b"loading ...")], [(1, "too_long")], [(998, b"\xff")]])
def test_what_a_library_prints_before_ready_is_ignored(before):
    played = play(Turns, starts(*before, (1, READY)))
    assert played.report.names == ("me",)
    assert set(played.statuses()) == {"ok"}


def test_a_machine_that_cannot_start_a_bot_blames_nobody():
    played = play(Turns, starts((0, "no_room")), good)
    assert [(fault.seat, fault.code) for fault in played.result.faults] == [(None, "host_fault")]
    assert played.result.status == "void"


# Answers and failures.


ONE = {"type": "action", "id": 1, "action": {"kind": "go", "n": 0}}


@pytest.mark.parametrize(
    ("lines", "status", "code"),
    [
        ([act], "ok", None),
        ([act, act], "ok", None),
        ([b"card is 7", b"best: 2", b"done", act], "protocol", "not_json"),
        ([b"[]", b"x", act], "protocol", "not_a_message"),
        ([b'{"type":"ready"}', act], "protocol", "not_asked_for"),
        (["too_long", act], "protocol", "too_long"),
        ([lambda m: act(m, id=9), act], "protocol", "not_asked_for"),
        ([lambda m: act(m, id=0), act], "protocol", "not_asked_for"),
        ([ONE, act], "ok", None),
        ([b"x"], "protocol", "not_json"),
        ([], "timeout", "timeout"),
        ([lambda m: act(m, action={"kind": "fly"})], "invalid", "unknown_kind"),
        ([lambda m: act(m, action={"kind": "go", "n": 9})], "invalid", "bad_value"),
        ([{"type": "error", "message": "x"}, act], "forfeit:crash", "crash"),
        ([{"type": "error", "id": 2, "message": "x"}], "error", "error"),
        ([{"type": "error", "id": 2, "message": "x"}, act], "error", "error"),
        ([act, {"type": "error", "id": 2, "message": "x"}], "ok", None),
        ([{"type": "error", "id": 1, "message": "x"}, act], "ok", None),
        ([b"x", {"type": "error", "id": 2, "message": "x"}], "protocol", "not_json"),
        ([{"type": "error", "id": 3, "message": "x"}, act], "protocol", "not_asked_for"),
        ([{"type": "error", "id": 0, "message": "x"}, act], "protocol", "not_asked_for"),
        ([b"x", "exited"], "forfeit:crash", "crash"),
        (["limit_exceeded"], "forfeit:limit_exceeded", "limit_exceeded"),
    ],
)
def test_one_request_has_one_result(lines, status, code):
    played = play(Turns, says({2: lines}), good)
    record = next(a for a in played.replay.steps[2].actions if a.seat == 0)
    found = f"forfeit:{record.code}" if record.status == "forfeit" else record.status
    assert (found, record.code) == (status, code)
    after = played.statuses()[2:]
    assert after == ([] if status.startswith("forfeit") else ["ok"] * 10)
    notices = [notice["request_id"] for notice in played.notices()]
    gone = status.startswith("forfeit")
    assert notices == ([] if status == "ok" or gone else [2])


def test_lines_between_requests_count_for_the_next_one():
    played = play(Turns, says({2: [act, b"bye"]}))
    assert played.statuses()[:4] == ["ok", "ok", "protocol", "ok"]


def test_an_answer_before_the_request_counts():
    played = play(Turns, says({1: [act, lambda m: act(m, id=2)], 2: []}))
    # The second line came when request 1 was already answered, so before request 2 was sent.
    assert played.statuses()[:3] == ["ok", "ok", "ok"]


# Which failures count. The first table of the specification.


def rows(played: Played) -> list[tuple[str, int]]:
    records = [a for step in played.replay.steps for a in step.actions if a.seat == 0]
    return [(record.status, (record.wall_ns or 0) // MS) for record in records]


def test_one_slow_answer_counts_once():
    played = play(Turns, slow({2: 450}, usual=1), good, failures=2)
    assert rows(played)[1:6] == [
        ("timeout", 100),
        ("timeout", 100),
        ("timeout", 100),
        ("timeout", 100),
        ("ok", 54),
    ]
    assert set(played.statuses()[5:]) == {"ok"}


@pytest.mark.parametrize(
    ("bot", "requests", "last"),
    [
        (says({n: [] for n in range(1, 99)}), 10, "forfeit:timeout"),
        (slow({}, usual=101), 10, "forfeit:timeout"),
        (slow(dict.fromkeys((1, 6, 11), 150)), 11, "forfeit:timeout"),
        (slow({2: 500}, before=(b"thinking",)), 7, "forfeit:protocol"),
        (says({n: [b"x"] for n in range(1, 99)}), 10, "forfeit:protocol"),
        (says({n: [b"x", act] for n in range(1, 99)}), 3, "forfeit:protocol"),
        (
            says({n: [lambda m: act(m, action={"kind": "no"})] for n in range(99)}),
            3,
            "forfeit:invalid",
        ),
        (says({n: [failed] for n in range(99)}), 3, "forfeit:error"),
        (says({1: [failed], 2: [b"x", act], 4: [failed]}), 4, "forfeit:error"),
    ],
)
def test_when_a_bot_forfeits(bot, requests, last):
    played = play(Turns, bot, good, about={"max_steps": 30})
    assert len(played.statuses()) == requests
    assert played.statuses()[-1] == last
    assert played.outcome.forfeits == (0,)
    [fault] = played.result.faults
    assert (fault.seat, fault.code, fault.step) == (0, last.partition(":")[2], requests - 1)
    # It still hears what happens, and how the match ends.
    assert len(played.got(0, "event")) >= 29
    assert played.got(0, "end")[0]["forfeited"]


def test_progress_during_one_slow_answer_counts_once():
    def bot(message):
        if message["type"] == "act" and message["id"] == 2:
            yield from [(90, b"thinking")] * 5
        yield from good(message)

    # Requests 2 to 5 count once. Request 6 has a bad line and an answer, so it counts too.
    assert play(Turns, bot, good).statuses()[1:7] == ["protocol"] * 5 + ["ok"]
    assert play(Turns, bot, good, failures=2).statuses()[-1] == "forfeit:protocol"


def test_without_a_default_action_any_failure_is_a_forfeit():
    class NoDefault(Turns):
        def default_action(self, seat):
            return None

    assert play(NoDefault, slow({3: 101}), good).statuses() == ["ok", "ok", "forfeit:timeout"]


def test_a_game_that_handles_faults_is_told_of_each_one():
    lines = {5: [b"x", act], 7: ["exited"]}

    def bot(message):
        if message["type"] == "act" and message["id"] in lines:
            yield from says(lines)(message)
        else:
            yield from slow({2: 250})(message)

    played = play(Turns, bot, good, about={"handles_faults": True})
    faults = [(turn.faults.get(0), 0 in turn.busy) for turn in Turns.seen]
    late = [("timeout", False), ("timeout", True)]
    assert faults[:4] == [(None, False), *late, (None, False)]
    assert faults[4:7] == [("protocol", False), (None, False), ("crash", False)]
    assert set(faults[7:]) == {("crash", False)}
    assert (played.result.faults, played.outcome.forfeits) == ((), ())
    assert [notice["applied"] for notice in played.notices()] == [None] * 3
    busy = [a.busy for step in played.replay.steps for a in step.actions if a.seat == 0]
    assert busy[:4] == [None, None, True, None]


def test_an_error_on_one_request_costs_that_move_and_the_bot_goes_on():
    played = play(Turns, says({2: [failed]}), good)
    assert played.statuses() == ["ok", "error"] + ["ok"] * 10
    [notice] = played.notices()
    assert notice == {
        "request_id": 2,
        "code": "error",
        "reason": "the bot's code failed: IndexError: no such card",
        "applied": {"kind": "go", "n": 0},
    }
    assert played.got(0, "act")[1]["default"] == notice["applied"]
    assert (played.result.faults, played.outcome.forfeits) == ((), ())


def test_the_game_alone_decides_what_an_error_costs():
    always = says({n: [failed] for n in range(99)})
    played = play(Turns, always, good, about={"handles_faults": True}, failures=1)
    assert played.statuses() == ["error"] * 12
    assert [turn.faults for turn in Turns.seen] == [{0: "error"}] * 12
    assert not any(turn.busy or turn.forfeits for turn in Turns.seen)
    assert (played.result.faults, played.outcome.forfeits) == ((), ())


@pytest.mark.parametrize("answer", [act, failed])
def test_a_late_answer_means_that_the_bot_is_free_again(answer):
    def bot(message):
        if message["type"] == "act" and message["id"] <= 3:
            # The bank is empty after request 1. The answer to request 2 is late, but it comes
            # before request 3 is sent, because the other player still thinks. Request 3 has none.
            if message["id"] < 3:
                yield (200, act(message)) if message["id"] == 1 else (150, answer(message))
        else:
            yield from good(message)

    clock = Clock(handshake_ms=1000, per_move_ms=100, bank_ms=100)
    played = play(Turns, bot, slow({2: 190}), clock=clock, failures=2)
    # The bot owed nothing when request 3 was sent, so that is a second counted failure.
    assert played.statuses() == ["ok", "timeout", "forfeit:timeout"]


def test_an_error_takes_time_like_an_answer():
    def bot(message):
        if message["type"] == "act" and message["id"] == 2:
            yield 160, failed(message)
        else:
            yield from good(message)

    clock = Clock(handshake_ms=1000, per_move_ms=100, bank_ms=70)
    played = play(Turns, bot, clock=clock)
    assert played.statuses()[:3] == ["ok", "error", "ok"]
    assert [message["bank_ms"] for message in played.got(0, "act")[:3]] == [70, 70, 10]
    # Late, it is a timeout. It then arrives during the next request, and is dropped.
    assert play(Turns, bot).statuses()[:4] == ["ok", "timeout", "ok", "ok"]


@pytest.mark.parametrize("text", ["", "\x1b[2J\u202e\x7f\n", "\N{GRINNING FACE}" * 1000])
def test_what_a_bot_says_about_an_error_is_safe_to_show(text):
    played = play(Turns, says({1: [lambda m: failed(m, text)]}))
    reason = played.notices()[0]["reason"]
    assert reason.startswith("the bot's code failed: ")
    assert len(reason) <= 200
    assert reason.isascii()
    assert reason.isprintable()


def test_a_request_without_a_default_action_names_none():
    class NoDefault(Turns):
        def default_action(self, seat):
            return None

    assert "default" not in play(NoDefault, good).got(0, "act")[0]


# Time.


def test_the_bank_pays_for_slow_answers():
    clock = Clock(handshake_ms=1000, per_move_ms=100, bank_ms=250)
    played = play(Turns, slow({1: 160.5, 2: 100, 3: 40, 4: 289.5, 5: 101}), good, clock=clock)
    assert [message["bank_ms"] for message in played.got(0, "act")[:6]] == [
        250,
        189,
        189,
        189,
        0,
        0,
    ]
    assert played.statuses()[:6] == ["ok", "ok", "ok", "ok", "timeout", "ok"]


def test_a_missed_deadline_empties_the_bank():
    clock = Clock(handshake_ms=1000, per_move_ms=100, bank_ms=250)
    played = play(Turns, slow({1: 351}), good, clock=clock)
    assert [message["bank_ms"] for message in played.got(0, "act")[:2]] == [250, 0]


def test_an_answer_exactly_at_the_deadline_is_in_time():
    assert play(Turns, slow({1: 100, 2: 100.0001}), good).statuses()[:2] == ["ok", "timeout"]


def test_players_who_are_asked_together_do_not_wait_for_each_other():
    played = play(Turns, slow({}, usual=60), slow({}, usual=90), good, about={"max_steps": 1})
    assert [record.wall_ns for record in played.replay.steps[1].actions] == [60 * MS, 90 * MS, MS]


def test_a_bot_is_paused_unless_it_is_asked():
    played = play(Turns, slow({2: 130}), slow({}, usual=80), about={"max_steps": 2})
    zero = played.world.bots[0].started
    times = [((at - zero) / MS, awake) for at, awake in played.world.bots[0].pauses]
    # After `ready`, then once for each request. The second ends at its deadline, 81 + 100.
    assert times == [(1, False), (1, True), (2, False), (81, True), (181, False)]


def test_a_game_can_let_bots_think():
    played = play(Turns, good, about={"background_thinking": True})
    assert played.world.bots[0].pauses == []
    assert played.got(0, "hello")[0]["paused"] is False


# Events.


def test_events_are_masked_and_come_after_every_step():
    played = play(Turns, good, good, about={"max_steps": 3})
    for seat, secrets in ((0, [1, 2, 3]), (1, [{"$redacted": True}] * 3)):
        events = [event for message in played.got(seat, "event") for event in message["events"]]
        assert [event["payload"]["secret"] for event in events] == secrets
        order = [message["type"] for message in played.world.bots[seat].got]
        assert order == ["hello", "act", "event", "act", "event", "act", "event", "end"]


def test_events_for_one_player_go_only_there():
    class Whisper(Turns):
        def apply(self, turn):
            super().apply(turn)
            self.emit("whisper", {}, visible_to=[1])

    played = play(Whisper, good, good, about={"max_steps": 1})
    kinds = [[e["kind"] for m in played.got(s, "event") for e in m["events"]] for s in (0, 1)]
    assert kinds == [["turn"], ["turn", "whisper"]]


def test_events_that_do_not_fit_in_one_line_are_split():
    world = Scripted(good)
    [bot] = world.start()
    player = Player(bot, 0, pauses=True)
    items = tuple(EventItem(kind=f"e{n}", payload={"text": "x" * 300_000}) for n in range(5))
    player.tell(items)
    assert [[event["kind"] for event in message["events"]] for message in bot.got] == [
        ["e0", "e1"],
        ["e2", "e3", "e4"],
    ]
    with pytest.raises(ValueError, match="bytes"):
        player.tell((EventItem(kind="big", payload={"text": "x" * (1 << 20)}),))


def test_a_bot_that_answers_without_reading_is_out(monkeypatch):
    def judge(self, at):
        return Fact("limit_exceeded", at, detail="unread") if len(self.got) > 4 else None

    monkeypatch.setattr(ScriptedBot, "judge_unread", judge)
    played = play(Turns, good)
    assert played.statuses()[-1] == "forfeit:limit_exceeded"
    assert "ok" in played.statuses()


# The end of a match, and void matches.


def test_the_step_limit_scores_the_position():
    played = play(Turns, good, about={"max_steps": 7})
    assert (len(played.replay.steps), played.report.steps) == (8, 7)
    assert (played.result.stopped, played.result.status) == ("step_limit", "completed")
    last = played.replay.steps[-1]
    assert (last.over, [request.request_id for request in last.requests]) == (False, [8])
    assert len(played.got(0, "act")) == 7


class Fails(Turns):
    def apply(self, turn):
        super().apply(turn)
        if self.turns == 3:
            raise ZeroDivisionError


def test_a_game_that_fails_voids_the_match_and_keeps_what_it_was_sent():
    played = play(Fails, slow({3: 101}), good, good)
    assert (played.result.status, played.result.outcome) == ("void", None)
    [fault] = played.result.faults
    assert (fault.seat, fault.code, fault.step) == (None, "game_error", 2)
    assert [(a.seat, a.status) for a in played.result.last_actions or ()] == [
        (0, "timeout"),
        (1, "ok"),
        (2, "ok"),
    ]
    assert played.result.notes == (
        "the game failed: apply failed: ZeroDivisionError: ",
        "it had just been sent the action of: 1, 2",
    )
    assert played.got(0, "end") == []


class Free(Turns):
    def legal(self, seat):
        return [allow("go"), allow_any("free")]

    def refuse(self, seat, action):
        if action.get("n") == 0:
            raise ZeroDivisionError


def test_an_action_that_breaks_refuse_is_invalid_and_the_match_goes_on():
    def breaks(message):
        return act(message, action={"kind": "free", "n": 0})

    played = play(Free, says({2: [breaks]}), good)
    assert played.statuses()[:3] == ["ok", "invalid", "ok"]
    assert played.result.status == "completed"
    [note] = played.result.notes
    assert "could not judge an action (step 1, player 0)" in note
    assert "ZeroDivisionError" not in played.notices()[0]["reason"]


class Judge(Free):
    """A game that decides itself what a failure costs, and that a strange bid can break."""

    properties = Turns.properties.model_copy(update={"handles_faults": True, "max_steps": 450})

    def refuse(self, seat, action):
        float(action["bid"])


def bids_nonsense(message):
    if message["type"] == "act":
        yield 1, act(message, action={"kind": "free", "bid": "," * 600})
    else:
        yield from good(message)


def test_a_bot_cannot_make_the_result_too_large_to_write():
    played = play(Judge, bids_nonsense)
    assert played.result.status == "completed"
    assert played.statuses() == ["invalid"] * 450
    notes = played.result.notes
    assert (len(notes), notes[-1]) == (51, "the game could not judge 400 more actions")
    assert max(map(len, notes)) == 300


def test_a_result_that_cannot_be_written_still_ends_the_replay(monkeypatch):
    monkeypatch.setattr("ergodiac.engine.match.loop._MAX_UNJUDGED", 1000)
    monkeypatch.setattr("ergodiac.engine.match.loop._MAX_NOTE", 1000)
    played = play(Judge, bids_nonsense)
    assert (played.result.status, played.result.outcome) == ("void", None)
    assert [(fault.seat, fault.code) for fault in played.result.faults] == [(None, "host_fault")]
    assert played.result.notes == (
        "the result cannot be written: a line has more than 200000 values",
    )
    assert len(played.replay.steps) == 451


def test_what_is_in_a_step_is_not_repeated_after_a_failure():
    class Unfinished(Turns):
        def outcome(self):
            raise ZeroDivisionError

    played = play(Unfinished, good, good, about={"max_steps": 3})
    assert (played.result.status, played.result.last_actions) == ("void", ())
    [note] = played.result.notes
    assert note.startswith("the game failed")


def test_a_game_that_is_too_slow_voids_the_match():
    class Slow(Turns):
        def apply(self, turn):
            super().apply(turn)
            _ = sum(range(3_000_000))

    result = play(Slow, good, about={"max_step_ms": 1}).result
    assert (result.status, result.faults[0].code) == ("void", "game_error")
    assert "max_step_ms is 1" in result.notes[0]


# A full replay.


def test_one_bot_cannot_fill_the_replay():
    text = "x" * 60_000

    def big(message):
        if message["type"] == "act":
            yield 1, act(message, action={"kind": "free", "text": text})
        else:
            yield from good(message)

    played = play(Free, big, good, about={"max_steps": 2000})
    statuses = played.statuses()
    share = 130_022_400 // 2 // 2
    size = len(json.dumps({"kind": "free", "text": text}, separators=(",", ":")))
    assert statuses.index("invalid") == share // size
    assert statuses[-1] == "forfeit:invalid"
    assert len(played.replay.steps) == 2001
    assert played.notices()[0]["code"] == "invalid"


def test_a_match_stops_before_the_replay_is_full():
    class Heavy(Turns):
        def state(self):
            return {**super().state(), "text": "x" * 1_000_000}

    played = play(Heavy, good, about={"max_steps": 2000, "max_bytes": 1 << 20})
    assert (played.result.stopped, played.result.status) == ("replay_full", "completed")
    assert 126 <= len(played.replay.steps) <= 129


def test_many_players_cannot_make_a_line_too_long():
    def big(message):
        if message["type"] == "act":
            yield 1, act(message, action={"kind": "free", "list": [[]] * 4_000})
        else:
            yield from good(message)

    played = play(Free, *[big] * 20, about={"max_steps": 2})
    assert played.result.status == "completed"
    assert played.statuses()[0] == "invalid"
    assert played.replay.steps[1].actions[0].code == "too_large"


# What the organiser must get right.


def test_wrong_settings_are_refused_before_anything_starts():
    def attempt(game, count=1, world=None, **changes):
        versions = tuple(BotVersion(name="b", version_hash="0" * 64) for _ in range(count))
        fields: dict[str, Any] = {"clock": CLOCK} | changes
        options = MatchSettings(match_id="m", game_version="1", bots=versions, **fields)
        world = world or Scripted(*[good] * count)
        file = Kept()
        with pytest.raises(ValueError, match=r".") as caught:
            play_match(options, connect(game), world, file, seed=SEED)
        assert (world.bots, file.getvalue()) == ([], b"")
        return str(caught.value)

    assert "for 2 to 2 players" in attempt(KuhnPoker)
    assert "only use wall_clock" in attempt(
        Turns, clock=CLOCK.model_copy(update={"mode": "cpu_time"})
    )
    world = Scripted(good)
    world.protections = replace(Protections(*[True] * 8), no_network=False)
    assert attempt(Turns, world=world, ranked=True).endswith("Missing: no_network")


# Playing again.


def test_a_changed_game_is_noticed():
    class Other(Turns):
        def state(self):
            return {**super().state(), "turns": min(self.turns, 4)}

    played = play(Turns, good)
    assert play_again(played.replay, connect(Other)) == "step 5 has another state"

    class Ends(Turns):
        def outcome(self):
            return Outcome(scores=(7.0,), reason="done")

    assert play_again(played.replay, connect(Ends)) == "the result is another"

    class Breaks(Turns):
        def legal(self, seat):
            return [allow("stay")]

    assert "requests" in (play_again(played.replay, connect(Breaks)) or "")


@pytest.mark.parametrize(("before", "after"), [(True, 1), (1, 1.0)])
def test_a_change_to_an_equal_value_is_noticed(before, after):
    class Shows(Turns):
        shown: Any = before

        def state(self):
            return {**super().state(), "shown": self.shown}

    played = play(Shows, good)
    Shows.shown = after
    assert play_again(played.replay, connect(Shows)) == "step 0 has another state"


def test_only_the_right_replay_can_be_played_again():
    replay = play(KuhnPoker, good, good, config={"hands": 2}).replay
    for wrong, host in (
        (replace(replay, seeds=None), connect(KuhnPoker, {"hands": 2})),
        (replay, connect(Turns)),
        (replay, connect(KuhnPoker)),
    ):
        with pytest.raises(RerunError):
            play_again(wrong, host)


def test_a_game_that_sends_nonsense_voids_the_match():
    side = GameSide(Turns)
    left = [3]

    def exchange(command: bytes) -> bytes:
        left[0] -= 1
        return b"nonsense" if left[0] == 0 else side.exchange(command)

    versions = (BotVersion(name="b", version_hash="0" * 64),)
    options = MatchSettings(match_id="m", game_version="1", bots=versions, clock=CLOCK)
    report = play_match(options, Host(exchange, {}), Scripted(good), Kept(), seed=SEED)
    assert report.result.faults[0].code == "game_error"
