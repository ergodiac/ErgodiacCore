"""Regressions for malformed hidden marks and visually empty names."""

import json
from pathlib import Path

import pytest

from ergodiac.core.replay import Header, Replay, Step
from ergodiac.core.replay_file import read_replay
from ergodiac.viewers.text import clean, text_view

EXAMPLE = Path(__file__).parents[2] / "specs" / "replay" / "example.jsonl"


@pytest.fixture
def example():
    return read_replay(EXAMPLE)


def replay_with_debug(example, debug):
    step = example.steps[0].model_dump(mode="json")
    step["debug"] = debug
    return Replay(
        header=Header.model_validate_json(example.header.model_dump_json()),
        steps=(Step.model_validate_json(json.dumps(step)),),
        verdict="incomplete",
    )


@pytest.mark.parametrize(
    "mark", [{"value": "secret"}, {"visible_to": [0]}, {"visible_to": "all", "value": "secret"}]
)
def test_broken_hidden_marks_in_debug_are_json(example, mark):
    text = "\n".join(text_view(replay_with_debug(example, {"$hidden": mark})))
    assert f"debug: {json.dumps({'$hidden': mark}, ensure_ascii=False)}" in text


def test_well_formed_hidden_mark_in_debug_keeps_short_form(example):
    replay = replay_with_debug(example, {"$hidden": {"visible_to": [0], "value": "secret"}})
    assert 'debug: <"secret" known to player 0>' in "\n".join(text_view(replay))


@pytest.mark.parametrize(
    "char", ["\u034f", "\u115f", "\u1160", "\u17b4", "\u17b5", "\u2800", "\u3164", "\uffa0"]
)
def test_visually_empty_characters_are_escaped(char):
    assert clean(char) == f"\\u{ord(char):04x}"


def test_variation_selectors_without_visible_bases_are_escaped():
    selectors = "\ufe00\ufe0f\u180b\u180c\u180d\u180f\U000e0100\U000e01ef"
    assert clean(selectors) == "".join(
        f"\\u{ord(char):04x}" if ord(char) <= 0xFFFF else f"\\U{ord(char):08x}"
        for char in selectors
    )


def test_emoji_variation_selector_is_unchanged():
    assert clean("\u2764\ufe0f") == "\u2764\ufe0f"
