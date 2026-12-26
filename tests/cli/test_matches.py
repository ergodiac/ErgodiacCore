"""`ergodiac match` with several matches, a seed, JSON and whole logs."""

import json
from pathlib import Path

import pytest

from ergodiac.cli import main
from ergodiac.core.replay_file import read_replay
from ergodiac.core.seeds import MasterSeed

pytestmark = pytest.mark.usefixtures("folder", "allowance")

DEFAULT = "return request.default"
# It draws from its own random numbers, so its play depends on the seed.
DRAWS = "return {'kind': 'bid', 'points': self.rng.randint(0, 5)}"
BEST = (
    "stones = request.observation['stones']",
    "return {'kind': 'take', 'count': stones % 4 or 1}",
)


def play(capsys, *arguments):
    status = main(["match", *arguments])
    out, err = capsys.readouterr()
    return status, out, err


def data(capsys, *arguments):
    status, out, err = play(capsys, *arguments, "--json")
    assert "Use only bots that you trust." in err
    return status, json.loads(out)


def without_times(found):
    for match in found["matches"]:
        for name in ("folder", "seconds", "slowest_ms"):
            del match[name]
    return found


def test_the_better_bot_wins_nearly_always(bot, capsys):
    # The random bot sometimes finds the best moves as well, so the seed is fixed.
    arguments = ("--matches", "6", "--seed", "1")
    status, out, _ = play(capsys, "take_stones", bot("mybot", *BEST), *arguments)
    assert status == 0
    lines = out.splitlines()
    assert lines[0].startswith("take_stones: 6 matches, ")
    assert lines[1].split()[:3] == ["mybot", "won", "6"]
    assert lines[2].split()[-3:] == ["average", "score", "0"]
    assert "Failures: none" in lines
    assert f"Replay and logs: {Path('matches/0001')}" in lines
    assert len(list(Path("matches/0001").iterdir())) == 6


def test_bots_swap_seats_with_the_same_seed(bot, capsys):
    _, found = data(capsys, "sealed_bid", bot("mybot", DRAWS), "--matches", "5", "--seed", "fF")
    assert [match["bots"] for match in found["matches"]] == [[0, 1], [1, 0], [0, 1], [1, 0], [0, 1]]
    assert [match["seed"] for match in found["matches"]] == ["ff", "ff", "100", "100", "101"]
    replay = read_replay(Path("matches/0001/0002/replay.jsonl"))
    assert replay.seeds is not None
    assert replay.seeds.master_seed == MasterSeed(f"{0xFF:064x}").hex
    assert replay.header is not None
    assert [player.name for player in replay.header.players] == ["random", "mybot"]


def test_the_same_seed_gives_the_same_table(bot, capsys):
    arguments = ("sealed_bid", bot("mybot", DRAWS), bot("other", DRAWS), "--matches", "4")
    _, first = data(capsys, *arguments, "--seed", "7")
    _, again = data(capsys, *arguments, "--seed", "7")
    _, other = data(capsys, *arguments, "--seed", "70")
    assert without_times(first) == without_times(again)
    assert first["bots"] != without_times(other)["bots"]


def test_the_seed_that_is_printed_repeats_a_match(bot, capsys):
    name = bot("mybot", DRAWS)
    _, out, _ = play(capsys, "sealed_bid", name)
    seed = out.split("add --seed ")[1].split()[0]
    _, again, _ = play(capsys, "sealed_bid", name, "--seed", seed)
    # Everything but the time is the same.
    scores = [line.split()[:5] for line in out.splitlines()[1:3]]
    assert scores == [line.split()[:5] for line in again.splitlines()[1:3]]


def test_json_has_the_failures(bot, capsys):
    name = bot("mybot", "print(1 / 0)")
    status, found = data(capsys, "take_stones", name)
    assert status == 0
    assert found["format_version"] == 0
    assert found["bots"][0] == {
        **{"name": "mybot", "won": 0, "drew": 0, "lost": 1},
        "average_score": 0,
    }
    [match] = found["matches"]
    assert match["folder"] == str(Path("matches/0001"))
    assert match["outcome"]["forfeits"] == [0]
    first = match["failures"][0]
    assert (first["seat"], first["code"]) == (0, "error")
    assert "ZeroDivisionError" in first["cause"]


def test_failures_are_counted_and_the_first_is_explained(bot, capsys):
    name = bot("mybot", "return request.default if request.step else print(1 / 0)")
    status, out, _ = play(capsys, "sealed_bid", name, "--matches", "4")
    assert status == 0
    assert "Failures of mybot: 4 error" in out
    assert f"The first are in {Path('matches/0001/0001')}, seed " in out
    assert out.count("Traceback") == 1
    assert "Failures of random" not in out


def test_a_match_without_a_result_is_the_last(folder, capsys):
    (folder / "broken.py").write_text("import nunpy\n")
    status, out, _ = play(capsys, "take_stones", "broken.py", "--matches", "50")
    assert status == 1
    assert "Match 1 of 50 had no result, so it was the last one" in out
    assert "No module named 'nunpy'" in out
    status, found = data(capsys, "take_stones", "broken.py")
    assert status == 1
    assert found["matches"][0]["outcome"] is None


def test_the_whole_log_can_be_shown(bot, capsys):
    lines = ("print(*range(30), sep='\\n')", DEFAULT)
    _, out, _ = play(capsys, "sealed_bid", bot("mybot", *lines), "--show-log")
    assert out.splitlines().count("0") == 10  # Once in every round.
    assert "The log of player 0 (mybot):" in out
    assert "The log of player 1 (random) is empty." in out


@pytest.mark.parametrize("other", [("--matches", "2"), ("--json",)])
def test_the_whole_log_is_for_one_match(other, folder, capsys):
    status, _, err = play(capsys, "take_stones", "--show-log", *other)
    assert status == 2
    assert "--show-log shows one match" in err
    assert not list(folder.iterdir())


@pytest.mark.parametrize(
    "arguments", [("--matches", "0"), ("--matches", "x"), ("--seed", "xyz"), ("--seed", "0" * 65)]
)
def test_wrong_numbers_are_refused(arguments, capsys):
    with pytest.raises(SystemExit) as stop:
        _ = main(["match", "take_stones", *arguments])
    assert stop.value.code == 2
    assert "argument --" in capsys.readouterr().err
