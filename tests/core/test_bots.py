"""What counts as a version of a bot. The expected hashes follow `specs/replay/README.md`."""

import hashlib
import os
import sys
from pathlib import Path

import pytest

from ergodiac.core.bots import BotFilesError, bot_files, bot_hash

COMMAND = ["python", "bot.py"]


def write(folder: Path, files: dict[str, bytes]) -> Path:
    for name, data in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_bytes(data)
    return folder


def version(folder: Path) -> str:
    return bot_hash(COMMAND, bot_files(folder))


def test_the_example_of_the_specification(tmp_path):
    expected = "d6b10357724460f1de817ce0b0b54a03f906019b3afc559140df9d34943cf2bf"
    assert version(write(tmp_path, {"bot.py": b"pass\n"})) == expected


def test_the_hash_written_out_in_full(tmp_path):
    folder = write(tmp_path, {"b/x.py": b"1", "b.py": b"2", "é.txt": b"", "Z": b"3"})
    lines = [b'["python","\\u00e9.txt"]']
    for name, data in (("Z", b"3"), ("b.py", b"2"), ("b/x.py", b"1"), ("é.txt", b"")):
        lines.append(name.encode() + b"\0" + hashlib.sha256(data).hexdigest().encode())
    text = b"".join(line + b"\n" for line in lines)
    assert bot_hash(["python", "é.txt"], bot_files(folder)) == hashlib.sha256(text).hexdigest()


def test_what_tools_leave_behind_does_not_count(tmp_path):
    before = version(write(tmp_path, {"bot.py": b"pass\n", "matches.py": b"", "a/b": b""}))
    more = [".venv/x.py", "__pycache__/bot.pyc", "a/__pycache__/b", "matches/1.jsonl", "a/.git/c"]
    folder = write(tmp_path, dict.fromkeys(more, b"x"))
    (folder / "empty").mkdir()
    os.utime(folder / "bot.py", (0, 0))
    assert version(folder) == before


@pytest.mark.parametrize(
    "change",
    [{"bot.py": b"pass"}, {"new": b""}, {"matches": b"a file, not a folder"}, {"a/bot.py": b"x"}],
)
def test_any_other_change_gives_another_hash(tmp_path, change):
    before = version(write(tmp_path, {"bot.py": b"pass\n", "a/bot.py": b""}))
    assert version(write(tmp_path, change)) != before


def test_the_command_counts(tmp_path):
    files = bot_files(write(tmp_path, {"bot.py": b""}))
    assert bot_hash(["python", "bot.py"], files) != bot_hash(["python bot.py"], files)


@pytest.mark.parametrize(
    "name", [".hidden/bot.py", "matches/bot.py", "./a/__pycache__/bot.py", ".bot.py", "a\\.b\\c.py"]
)
def test_a_command_cannot_use_a_file_that_was_not_counted(tmp_path, name):
    files = bot_files(write(tmp_path, {"bot.py": b""}))
    with pytest.raises(BotFilesError, match="not counted"):
        _ = bot_hash(["python", name], files)


@pytest.mark.parametrize(
    "part",
    [
        "/home/me/.venv/bin/python",
        "C:\\me\\.venv\\python.exe",
        "../x",
        "-O",
        "",
        "matches",
        "a/matches",
    ],
)
def test_a_command_can_use_what_is_not_in_the_folder(tmp_path, part):
    assert bot_hash([part, "bot.py"], bot_files(write(tmp_path, {"bot.py": b""})))


@pytest.mark.skipif(sys.platform == "win32", reason="links need a permission on Windows")
@pytest.mark.parametrize("target", ["bot.py", "/", "missing"])
def test_a_link_is_refused(tmp_path, target):
    folder = write(tmp_path, {"bot.py": b"", ".venv/python": b""})
    (folder / ".venv" / "link").symlink_to(target)
    assert list(bot_files(folder)) == ["bot.py"]
    (folder / "link").symlink_to(target)
    with pytest.raises(BotFilesError, match="'link' is not an ordinary file"):
        _ = bot_files(folder)


@pytest.mark.skipif(sys.platform != "linux", reason="only Linux allows such a name")
def test_a_name_that_is_not_text_is_refused(tmp_path):
    _ = Path(os.fsdecode(os.fsencode(tmp_path) + b"/\xff")).write_bytes(b"")
    with pytest.raises(BotFilesError, match="is not UTF-8"):
        _ = bot_files(tmp_path)
