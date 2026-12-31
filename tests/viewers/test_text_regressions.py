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


@pytest.mark.parametrize("mark", [{"value": "secret"}, {"visible_to": [0]}])
def test_broken_hidden_marks_in_debug_are_json(example, mark):
    text = "\n".join(text_view(replay_with_debug(example, {"$hidden": mark})))
    assert f'debug: {json.dumps({"$hidden": mark}, ensure_ascii=False)}' in text


def test_well_formed_hidden_mark_in_debug_keeps_short_form(example):
    replay = replay_with_debug(example, {"$hidden": {"visible_to": [0], "value": "secret"}})
    assert "debug: <\"secret\" known to player 0>" in "\n".join(text_view(replay))


