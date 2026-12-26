"""`ergodiac replay`."""

import gzip
import subprocess
import sys
from pathlib import Path

import pytest

from ergodiac.cli import main

EXAMPLE = Path(__file__).parents[2] / "specs" / "replay" / "example.jsonl"
DATA = EXAMPLE.read_bytes()
LINES = DATA.splitlines(keepends=True)


def test_a_replay_is_shown(capsys):
    assert main(["replay", str(EXAMPLE)]) == 0
    out, err = capsys.readouterr()
    assert out.startswith("high_card, rules version 1\n")
    assert '<"7h" known to player 0>' in out
    assert "player 0 (alpha): score 1, rank 1" in out
    assert err == ""


def test_the_options(capsys):
    assert main(["replay", str(EXAMPLE), "--player", "1"]) == 0
    assert "Ah" not in capsys.readouterr().out
    assert main(["replay", str(EXAMPLE), "--full"]) == 0
    assert "random: deck" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("data", "status", "words"),
    [
        (gzip.compress(DATA), 0, "reason: cards_shown"),
        (b"".join(LINES[:2]), 0, "The file ends here."),
        (DATA[:-30], 0, "The file ends here."),
        (gzip.compress(DATA)[:-60], 0, "The file ends here."),
        (DATA + b"more\n", 1, "Warning: the file is damaged"),
        (LINES[0] + b"\xff\x1b[2J\n", 1, "line 2: not JSON"),
    ],
)
def test_unfinished_and_damaged_files(tmp_path, capsys, data, status, words):
    file = tmp_path / "match.jsonl"
    file.write_bytes(data)
    assert main(["replay", str(file)]) == status
    out, err = capsys.readouterr()
    assert out.startswith("high_card")
    assert words in out
    assert "\x1b" not in out
    assert err == ""


@pytest.mark.parametrize(
    ("data", "words"),
    [
        (None, "cannot be read"),
        (b"", "not a replay"),
        (b"\x89PNG\r\n", "not a replay"),
        (b"\x1f\x8bno", "not a replay"),
        (DATA.replace(b'"format_version":1', b'"format_version":2'), "cannot read this format"),
        (b"[" * 300_000, "values"),
    ],
)
def test_a_file_that_cannot_be_shown_gets_a_message(tmp_path, capsys, data, words):
    file = tmp_path / "match.jsonl"
    if data is not None:
        file.write_bytes(data)
    assert main(["replay", str(file)]) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("ergodiac replay: ")
    assert words in err
    assert err.count("\n") == 1


def test_the_folder_of_a_match(folder, bot, allowance, capsys):
    bot("mine", 'return {"kind": "take", "count": 9}')
    assert main(["match", "take_stones", "mine"]) == 0
    capsys.readouterr()
    assert main(["replay", str(Path("matches", "0001"))]) == 0
    out = capsys.readouterr().out
    assert "player 0 (mine): invalid (bad_value: count is outside 1 to 3)" in out
    assert "result: completed" in out


def test_the_folder_of_several_matches_names_one(folder, bot, allowance, capsys):
    bot("mine", "return request.default")
    assert main(["match", "take_stones", "mine", "--matches", "2"]) == 0
    assert main(["replay", str(Path("matches", "0001"))]) == 2
    assert f"such as {Path('matches', '0001', '0001')}\n" in capsys.readouterr().err


def test_wrong_arguments(tmp_path, capsys):
    assert main(["replay", str(tmp_path)]) == 2
    assert "is a folder without a replay.jsonl" in capsys.readouterr().err
    assert main(["replay", str(EXAMPLE), "--player", "2"]) == 2
    assert "there is no player 2" in capsys.readouterr().err


def test_a_reader_that_stops_early_is_no_error(tmp_path):
    step = LINES[2].replace(b'"over":true', b'"over":false')
    steps = [step.replace(b'"step":1', f'"step":{n}'.encode()) for n in range(1, 5000)]
    file = tmp_path / "long.jsonl"
    file.write_bytes(b"".join([*LINES[:2], *steps]))
    command = [sys.executable, "-m", "ergodiac.cli", "replay", str(file)]
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
        assert process.stdout is not None
        assert process.stderr is not None
        assert process.stdout.readline().startswith(b"high_card")
        process.stdout.close()
        assert process.stderr.read() == b""
    assert process.returncode == 0


def test_an_old_terminal_does_not_stop_it(tmp_path):
    file = tmp_path / "match.jsonl"
    file.write_bytes(LINES[0].replace(b'"alpha"', '"囲碁"'.encode()))
    code = f"from ergodiac.cli import main; main(['replay', {str(file)!r}])"
    result = subprocess.run(
        [
            sys.executable,
            "-X",
            "utf8=0",
            "-c",
            f"import sys; sys.stdout.reconfigure(encoding='cp1252'); {code}",
        ],
        check=True,
        capture_output=True,
    )
    assert b"player 0 (??)" in result.stdout
