"""Replays can be damaged in the middle or saved before they finish."""

import io
from dataclasses import replace
from pathlib import Path

from ergodiac.core.replay_file import read_replay, write_replay

EXAMPLE = Path(__file__).parents[2] / "specs" / "replay" / "example.jsonl"


def test_an_extra_line_that_is_not_json_is_damage():
    lines = EXAMPLE.read_bytes().splitlines(keepends=True)
    replay = read_replay(io.BytesIO(b"".join([*lines[:2], b"not json\n", *lines[2:]])))
    assert (replay.verdict, len(replay.steps)) == ("damaged", 1)


def test_a_replay_without_a_result_can_be_written_and_is_incomplete(tmp_path):
    whole = read_replay(EXAMPLE)
    saved = tmp_path / "partial.jsonl"
    with saved.open("wb") as file:
        write_replay(replace(whole, result=None, seeds=None), file)
    replay = read_replay(saved)
    assert (replay.verdict, replay.result, replay.steps) == ("incomplete", None, whole.steps)
