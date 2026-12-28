"""The hash of a bot whose files are in an archive. It is that of the same files in a folder."""

import hashlib
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from ergodiac.core.bots import BotFilesError, bot_files, bot_hash, bot_hash_of_digests

COMMAND = ["python", "bot.py"]


def digests(files: dict[str, bytes]) -> dict[str, str]:
    return {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}


@pytest.mark.parametrize("step", [1, -1])
def test_it_is_the_hash_of_the_folder(tmp_path: Path, step: int):
    files = {
        "bot.py": b"pass\n",
        "Z": b"1",
        "b/x.py": b"2",
        "b.py": b"3",
        "é.txt": b"",
        "matches": b"a file, not a folder",
        # What tools leave behind.
        ".env": b"x",
        "a/.git/c": b"x",
        "a/__pycache__/bot.pyc": b"x",
        "matches.d/matches/1.jsonl": b"x",
    }
    for name, data in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_bytes(data)
    ordered = dict([*files.items()][::step])
    expected = bot_hash(COMMAND, bot_files(tmp_path))
    assert bot_hash_of_digests(COMMAND, digests(ordered)) == expected


def test_the_example_of_the_specification():
    expected = "d6b10357724460f1de817ce0b0b54a03f906019b3afc559140df9d34943cf2bf"
    assert bot_hash_of_digests(COMMAND, digests({"bot.py": b"pass\n"})) == expected


@pytest.mark.parametrize("name", ["/etc/passwd", "../x", "a/../x", "a//b", "a/", "", ".", "a\0b"])
def test_a_path_that_is_not_inside_the_folder_is_refused(name: str):
    with pytest.raises(BotFilesError, match="not the path of a file inside"):
        _ = bot_hash_of_digests(COMMAND, digests({"bot.py": b"", name: b""}))


def test_a_name_that_is_not_text_is_refused():
    with pytest.raises(BotFilesError, match="not UTF-8"):
        _ = bot_hash_of_digests(COMMAND, digests({"bot.py": b"", "\udc80": b""}))


def test_the_command_cannot_use_a_file_that_does_not_count():
    with pytest.raises(BotFilesError, match="not counted"):
        _ = bot_hash_of_digests(["python", ".bot.py"], digests({".bot.py": b""}))


@given(st.dictionaries(st.text(min_size=1, max_size=4), st.binary(max_size=2), max_size=4))
def test_any_name_gives_a_hash_or_a_clear_refusal(files: dict[str, bytes]):
    try:
        found = bot_hash_of_digests(COMMAND, digests(files))
    except BotFilesError:
        return
    assert len(found) == 64
