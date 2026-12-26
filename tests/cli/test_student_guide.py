"""The guide for students: its commands and its code work, and print what it shows."""

import re
import shlex
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from ergodiac.cli import main

ROOT = Path(__file__).parents[2]
GUIDE = (ROOT / "docs/your-first-bot.md").read_text(encoding="utf-8")
FAILS = (ROOT / "docs/when-your-bot-fails.md").read_text(encoding="utf-8")
BLOCK = re.compile(r"^```(\w+)\n(.*?)^```$", re.MULTILINE | re.DOTALL)
INSTALL, PLAY = GUIDE.split("## 2. ")

TAKE = 'return {"kind": "take", "count": 1}'
# What a bot does in `act`, or in its whole file, to get each message of the table.
IN_ACT = {
    "KeyError: 'stone'": 'request.observation["stone"]',
    "act() returned None": "pass",
    "illegal move: count is outside 1 to 3": TAKE.replace("1", "4"),
    "illegal move: take needs the field count": TAKE.replace("count", "cuont"),
    "illegal move: kind is not one of: take": TAKE.replace("take", "grab"),
    "EOFError: EOF when reading a line": "input()",
    "EOFError: breakpoint() needs a keyboard": "breakpoint()",
    "SystemExit: None": "exit()",
    "you stored a list in self.events": f"self.events = []; {TAKE}",
    "the bot stopped: it ended with code": "import os; os._exit(3)",
}
AS_FILE = {
    "did not start: start() failed: TypeError": (
        "from ergodiac.sdk import Bot, run\n"
        "class MyBot(Bot):\n"
        "    def start(self): 1 + 'a'\n"
        "    def act(self, request): pass\n"
        "run(MyBot)\n"
    ),
    "did not start: it ended at once, without playing": "import ergodiac.sdk\n",
    "did not start: it ended with code 1": "def act(self, request:\n",
    "ModuleNotFoundError: No module named 'nunpy'": "import nunpy\n",
}
OTHERS = {
    "no answer within 1000 ms",
    "It forfeited, because it missed 10 requests in a row",
    "hides Python's own module random",
    "there is no bot 'mybot' here",
}

pytestmark = pytest.mark.usefixtures("folder", "allowance")


def same_everywhere(text):
    """Replace what differs between two computers: times, addresses, and Windows' paths."""
    text = re.sub(r"\d+\.\d s\b|[\d.]+ ms\b|0x[0-9a-f]+|\(0:00:[\d.]+\)", "?", text)
    return [line.rstrip() for line in text.replace("\\", "/").splitlines()]


def assert_shown(expected, output):
    """Check that the output has the lines of the guide, in their order. It may have more."""
    lines = iter(same_everywhere(output))
    for line in same_everywhere(expected):
        assert line in lines, f"{line!r} is not in its place in:\n{output}"


def run_by_hand(arguments, answers):
    """Start `python -m ergodiac.sdk ...`, and type something."""
    return subprocess.run(
        [sys.executable, *arguments], input=answers, capture_output=True, text=True, check=False
    )


def write_bot(code):
    Path("mybot").mkdir(exist_ok=True)
    Path("mybot/bot.py").write_text(code, encoding="utf-8")


def test_the_guide_from_the_first_bot_to_the_first_mistake(capsys):
    commands, compared, output = 0, 0, ""
    for language, text in BLOCK.findall(PLAY):
        if language == "python":
            assert Path("mybot/bot.py").exists()  # `ergodiac new` made it.
            write_bot(text)
        elif language == "sh":
            for command in text.splitlines():
                program, *arguments = shlex.split(command)
                assert program == "ergodiac"
                assert main(arguments) == 0
                commands += 1
            output = capsys.readouterr().out
        else:
            assert_shown(text, output)
            compared += 1
    assert (commands, compared) == (7, 4)


def test_the_guide_installs_every_package_of_the_command():
    project = tomllib.loads((ROOT / "packages/cli/pyproject.toml").read_text("utf-8"))["project"]
    [line] = re.findall(r"^pip install (.*)$", INSTALL, re.MULTILINE)
    names = [
        tomllib.loads((ROOT / folder / "pyproject.toml").read_text("utf-8"))["project"]["name"]
        for folder in line.split()
    ]
    needed = [name.partition("==")[0] for name in project["dependencies"]]
    ours = [name for name in needed if name.startswith("ergodiac")]
    assert sorted(names) == sorted([project["name"], *ours])
    assert "uv pip install --no-editable ./packages/cli\n" in INSTALL
    assert project["requires-python"] == ">=3.12"
    assert "Python 3.12 or newer" in INSTALL


def test_the_links_lead_somewhere():
    for text in (GUIDE, FAILS):
        for link in re.findall(r"\]\((?!https:)([^)]+)\)", text):
            file, _, title = link.partition("#")
            target = (ROOT / "docs" / file).read_text("utf-8") if file else text
            titles = re.findall(r"^#+ (.*)$", target, re.MULTILINE)
            anchors = [re.sub(r"[^\w -]", "", each.lower()).replace(" ", "-") for each in titles]
            assert not title or title in anchors


def test_the_table_has_the_messages_that_are_tested():
    assert set(re.findall(r"^\| `(.*?)` \|", FAILS, re.MULTILINE)) == {*IN_ACT, *AS_FILE, *OTHERS}


@pytest.mark.parametrize(("message", "line"), IN_ACT.items())
def test_a_mistake_in_act_gets_the_message(message, line, bot, capsys):
    assert main(["match", "take_stones", bot("mybot", line)]) == 0
    assert message in capsys.readouterr().out


@pytest.mark.parametrize(("message", "code"), AS_FILE.items())
def test_a_mistake_in_the_file_gets_the_message(message, code, capsys):
    write_bot(code)
    assert main(["match", "take_stones", "mybot"]) == 1
    assert message in capsys.readouterr().out


def test_a_mistake_in_the_folder_gets_the_message(bot, capsys):
    assert main(["match", "take_stones", "mybot"]) == 2
    assert "there is no bot 'mybot' here" in capsys.readouterr().err
    bot("mybot", TAKE)
    Path("mybot/random.py").touch()
    assert main(["match", "take_stones", "mybot"]) == 2
    assert "hides Python's own module random" in capsys.readouterr().err


def test_a_slow_bot_is_explained_as_the_guide_shows(allowance, capsys):
    allowance(300)
    [slow, _], [shown] = (
        [text for kind, text in BLOCK.findall(FAILS) if kind == wanted]
        for wanted in ("python", "text")
    )
    write_bot(slow)
    assert main(["match", "take_stones", "mybot", "--seed", "1"]) == 0
    assert_shown(shown, capsys.readouterr().out)


def test_a_bot_that_is_stuck_forfeits_as_the_guide_says(bot, allowance, capsys):
    allowance(100)
    assert main(["match", "kuhn_poker", bot("mybot", "while True: pass")]) == 0
    assert "It forfeited, because it missed 10 requests in a row" in capsys.readouterr().out


def test_a_bot_can_be_stopped_as_the_guide_shows(capsys):
    [_, stops], [command] = (
        [text for kind, text in BLOCK.findall(FAILS) if kind == wanted]
        for wanted in ("python", "sh")
    )
    write_bot(stops)
    assert main(["match", "take_stones", "mybot", "--seed", "1"]) == 0
    assert "breakpoint() needs a keyboard" in capsys.readouterr().out
    program, *arguments = shlex.split(command)
    assert program == "python"
    # The match with this seed starts with the bot, at 15 stones.
    done = run_by_hand(arguments, "p stones * 111\nn\nq\ny\n")
    assert "1665" in done.stdout
    assert "Your code failed" not in done.stderr
