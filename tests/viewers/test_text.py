"""The text view of a replay."""

import io
import json
from dataclasses import replace
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from ergodiac.core.hidden import hidden
from ergodiac.core.replay import Audience, Header, Replay, ReplayError, Result, Step, publish
from ergodiac.core.replay_file import read_replay
from ergodiac.viewers.text import clean, text_view

EXAMPLE = Path(__file__).parents[2] / "specs" / "replay" / "example.jsonl"


@pytest.fixture
def example():
    return read_replay(EXAMPLE)


def show(replay, **options):
    return "\n".join(text_view(replay, **options))


def build(example, *steps, result=None, **header):
    """A replay with the header of the example and other steps."""
    fields = [{"state": {}, "over": False} | step for step in steps]
    return Replay(
        header=Header.model_validate_json(
            json.dumps(example.header.model_dump(mode="json") | header)
        ),
        steps=tuple(
            Step.model_validate_json(json.dumps({"step": number} | step))
            for number, step in enumerate(fields)
        ),
        result=None if result is None else Result.model_validate_json(json.dumps(result)),
        verdict="incomplete" if result is None else "complete",
    )


def action(status="ok", move=None, **fields):
    return {"actions": [{"seat": 0, "request_id": 1, "status": status, "action": move} | fields]}


def test_the_whole_example(example):
    assert show(example) == (
        "high_card, rules version 1\n"
        "  match: example-1, started 2030-01-02T03:04:05Z\n"
        "  player 0 (alpha)\n"
        "  player 1 (beta)\n"
        "  settings: cards=4\n"
        "  time: 1000 ms for each move, and 5000 ms in the bank\n"
        "  shown: everything, also what was hidden from players\n"
        "  Each step shows the parts of the state that changed.\n"
        "\n"
        "step 0: the start\n"
        '  event: dealt card="7h" (seen by player 0)\n'
        '  event: dealt card="2c" (seen by player 1)\n'
        '  state: hands=[[<"7h" known to player 0>], [<"2c" known to player 1>]]\n'
        '  state: deck=[<"Ah" known to nobody>, <"Kd" known to nobody>]\n'
        "  next: player 0 (play), player 1 (play)\n"
        "\n"
        "step 1\n"
        '  player 0 (alpha): play card="7h" [1.5 ms]\n'
        '  player 1 (beta): play card="2c" [1.5 ms]\n'
        '  event: shown cards=["7h", "2c"]\n'
        '  state: hands=[[], []], table=["7h", "2c"]\n'
        "  The game is over.\n"
        "\n"
        "result: completed\n"
        "  reason: cards_shown\n"
        "  player 0 (alpha): score 1, rank 1\n"
        "  player 1 (beta): score 0, rank 2"
    )


def test_one_player_sees_only_their_own(example):
    text = show(example, player=1)
    start = text[: text.index("step 1")]
    assert "shown: only what player 1 could see" in start
    assert "7h" not in start
    assert 'event: dealt card="2c" (private)' in start
    assert 'hands=[[<hidden>], ["2c"]], deck=[<hidden>, <hidden>]' in start
    assert "player 0 (alpha): a move that this copy does not show" in text
    assert 'player 1 (beta): play card="2c"' in text
    assert "Ah" not in text
    assert "Kd" not in text


def test_full_shows_the_whole_state_and_the_draws(example):
    text = show(example, full=True)
    assert text.count("Ah") == 2
    assert "random: deck shuffle(4) = (3, 1, 0, 2)" in text


@pytest.mark.parametrize("player", [-1, 2])
def test_a_player_who_is_not_in_the_match(example, player):
    with pytest.raises(ReplayError, match="has players 0 and 1"):
        text_view(example, player=player)


def test_published_copies(example):
    seat = Audience(kind="player", seat=0)
    own = publish(example, seat, reveal=False, seeds=False)
    assert show(own) == show(own, player=0) == show(example, player=0)
    with pytest.raises(ReplayError, match="published copy"):
        text_view(own, player=1)
    revealed = publish(example, seat, reveal=True, seeds=False)
    assert "shown: everything" in show(revealed)
    with pytest.raises(ReplayError, match="published copy"):
        text_view(revealed, player=0)
    spectator = publish(example, Audience(kind="spectator"), reveal=False, seeds=False)
    assert "shown: only what a spectator could see" in show(spectator)


@pytest.mark.parametrize(
    ("step", "expected"),
    [
        (action(move={"kind": "take", "n": 1}), "take n=1"),
        (action(move={"n": 1}), '{"n": 1}'),
        (action(), "no move"),
        (
            action("invalid", {"kind": "take", "n": 1}, code="bad_value", reason="n is 9"),
            "invalid (bad_value: n is 9). The move that counted: take n=1",
        ),
        (
            action("timeout", {"kind": "pass"}, code="timeout", wall_ns=1_200_000_000),
            "timeout. The move that counted: pass [1200.0 ms]",
        ),
        (
            action("timeout", code="timeout", busy=True),
            "timeout (still busy with an earlier request)",
        ),
        (action("forfeit", code="crash"), "forfeits (crash)"),
        (action("from the future", {"kind": "a b"}), '"from the future". The move that'),
    ],
)
def test_actions(example, step, expected):
    assert f"  player 0 (alpha): {expected}" in show(build(example, step))


def test_a_withheld_failure_does_not_look_like_no_move(example):
    step = action("invalid", {"kind": "take", "n": 1}, code="bad_value", reason="n is 9")
    line = "invalid (bad_value). The move that counted: a move that this copy does not show"
    text = show(build(example, step), player=1)
    assert line in text
    assert "n is 9" not in text


def test_only_changes_of_the_state_are_shown(example):
    steps = [{"state": state} for state in ({"a": 1, "b": 2}, {"a": True, "b": 2}, {"a": True}, 5)]
    text = show(build(example, *steps))
    assert "state: a=1, b=2\n" in text
    assert "state: a=true\n" in text
    assert "state: b is gone\n" in text
    assert "state: 5, a is gone\n" in text
    same = show(build(example, steps[0], steps[0]))
    assert same.count("state: ") == 1


def test_long_values_are_shortened_unless_full(example):
    replay = build(example, {"state": {"text": "x" * 1000}})
    assert "x... (1002 characters)" in show(replay)
    assert "x" * 1000 in show(replay, full=True)


@pytest.mark.parametrize(
    ("result", "expected"),
    [
        (
            {
                "status": "completed",
                "outcome": {"scores": [0.5, 1e20], "reason": "forfeit", "forfeits": [0]},
                "faults": [{"seat": 0, "code": "crash", "step": 3}],
                "stopped": "step_limit",
            },
            [
                "reason: forfeit",
                "player 0 (alpha): score 0.5, forfeited",
                "player 1 (beta): score 1e+20",
                "stopped early: step_limit",
                "fault: crash, caused by player 0 (alpha), asked in step 3",
            ],
        ),
        (
            {
                "status": "void",
                "outcome": None,
                "faults": [{"seat": None, "code": "game_error"}],
                "notes": ["The game failed."],
                "last_actions": action(move={"kind": "take"})["actions"],
            },
            [
                "result: void",
                "The match has no scores.",
                "fault: game_error, caused by no player",
                "The game failed after it was sent this:",
                "player 0 (alpha): take",
                "note: The game failed.",
            ],
        ),
    ],
)
def test_results(example, result, expected):
    text = show(build(example, {}, result=result))
    for line in expected:
        assert line in text


def test_every_cut_and_every_damaged_line(example):
    lines = EXAMPLE.read_bytes().splitlines(keepends=True)
    for number in range(1, len(lines)):
        cut = read_replay(io.BytesIO(b"".join(lines[:number])))
        damaged = read_replay(io.BytesIO(b"".join([*lines[:number], b"{\n"])))
        for player in (None, 0):
            assert "The file ends here." in show(cut, player=player)
            text = show(damaged, player=player)
            warning = f"Warning: the file is damaged, so this may be wrong (line {number + 1}: "
            assert text.count(warning) == 2
            assert "The file ends here." not in text


@pytest.mark.parametrize("data", [b"", b"hello\n", b'{"type":"footer"}\n', b"\x1f\x8bno"])
def test_a_file_that_is_not_a_replay(data):
    with pytest.raises(ReplayError, match="not a replay"):
        text_view(read_replay(io.BytesIO(data)))


def test_hostile_text_is_escaped_everywhere(example):
    bad = "\x1b]0;x\x07\r\n\x9b2J\u202e"
    step = {
        "actions": action("ok" + bad, {"kind": bad, bad: bad}, code=bad, reason=bad)["actions"],
        "events": [{"kind": bad, "payload": {bad: hidden(bad, [0])}, "visible_to": None}],
        "draws": [{"stream": bad, "op": bad, "args": [1], "value": 1}],
        "requests": [{"request_id": 1, "seat": 0, "phase": bad}],
        "state": {bad: [bad, {bad: bad}]},
        "debug": bad,
    }
    replay = build(
        example,
        step,
        match_id=bad,
        config={bad: bad},
        game={"name": bad, "version": bad, "rules_version": 1},
        players=[{"name": bad, "version_hash": "a" * 64}] * 2,
        result={
            "status": bad,
            "outcome": {"scores": [1, 0], "reason": "done", "detail": {bad: bad}},
            "faults": [{"seat": 0, "code": bad}],
            "stopped": bad,
            "notes": [bad],
        },
    )
    replay = replace(replay, verdict="damaged", problem=bad)
    for player, full in ((None, False), (None, True), (0, False), (1, False)):
        lines = list(text_view(replay, player=player, full=full))
        assert all(line.isprintable() for line in lines)
        assert "\\u001b]0;x" in "\n".join(lines)


@given(st.text())
def test_clean_text_is_one_printable_line(text):
    shown = clean(text)
    assert shown.isprintable()
    assert (shown == text) == text.isprintable()


def test_ordinary_text_in_any_language_is_kept():
    assert clean("Zoë 囲碁 ♞ 7h") == "Zoë 囲碁 ♞ 7h"
    assert clean("a\nb\U000e0001") == "a\\u000ab\\U000e0001"
