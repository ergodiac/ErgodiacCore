"""The ladder against `specs/ladder/vectors.json`, which every version must reproduce."""

import json
import struct
from pathlib import Path

import pytest
from made import version

from ergodiac.core.outcome import Outcome
from ergodiac.core.replay import Fault, Result
from ergodiac.core.seeds import MasterSeed
from ergodiac.engine.ladder import Entry, GameResult, LadderRules, Player
from ergodiac.engine.ladder.progress import next_game
from ergodiac.engine.ladder.rating import leaderboard
from ergodiac.engine.ladder.rounds import block_seats, plan_round, should_pause

FILE = Path(__file__).parents[2] / "specs/ladder/vectors.json"
VECTORS = json.loads(FILE.read_text(encoding="utf-8"))


def bits(number):
    """Write a floating-point number as the file does."""
    return struct.pack(">d", number).hex()


def result(ending):
    ranks, scores = ending.get("ranks"), ending.get("scores")
    if ranks or scores:
        outcome = Outcome(
            scores=tuple(scores or [0] * len(ranks)),
            ranks=tuple(ranks) if ranks else None,
            reason="over",
        )
        return Result(status="completed", outcome=outcome, faults=())
    faults = [(seat, "handshake_failed") for seat in ending.get("did_not_start", ())]
    faults += [(None, code) for code in ("game_error", "host_fault") if code in ending]
    faults = tuple(Fault(seat=seat, code=code) for seat, code in faults)
    return Result(status="void", outcome=None, faults=faults)


def played(number, players, ending, *, block=1, game=0):
    return GameResult(
        match_id=str(number),
        round=1,
        block=block,
        game=game,
        players=tuple(Player(entry=name, version=version(which)) for name, which in players),
        rules_version=1,
        higher_score_wins=ending.get("higher_score_wins", True),
        result=result(ending),
    )


def read_ladder(vector):
    entries = [
        Entry(**{**entry, "version": version(entry["version"])}) for entry in vector["entries"]
    ]
    games = [
        played(number, game["players"], game, block=game["block"])
        for number, game in enumerate(vector["games"])
    ]
    return entries, games, LadderRules(**vector["rules"])


def write_line(line):
    return {
        "name": line.entry.name,
        "rating": bits(line.rating.value),
        "low": bits(line.rating.low),
        "high": bits(line.rating.high),
        "place": line.place,
        "best": line.best,
        "worst": line.worst,
        "games": line.games,
        "current": line.current,
        "provisional": line.provisional,
    }


@pytest.mark.parametrize("vector", VECTORS["ladders"])
def test_the_leaderboard_matches_the_vectors(vector):
    assert [write_line(line) for line in leaderboard(*read_ladder(vector))] == vector["leaderboard"]


@pytest.mark.parametrize("vector", VECTORS["ladders"])
def test_the_tables_match_the_vectors(vector):
    entries, _, _ = read_ladder(vector)
    games = {line["name"]: line["games"] for line in vector["leaderboard"]}
    seed = MasterSeed(bytes([vector["seed_byte"]] * 32).hex())
    tables = plan_round(entries, games, vector["players"], seed, vector["round"])
    assert [list(table) for table in tables] == vector["tables"]
    seats = [list(block_seats(table, game)) for table in tables[:1] for game in range(len(table))]
    assert seats == vector["seats_of_first_table"]


@pytest.mark.parametrize("vector", VECTORS["blocks"])
def test_the_games_of_a_block_match_the_vectors(vector):
    players = [(f"p{seat}", 1) for seat in range(vector["players"])]
    done = []
    for number, ending in zip(vector["games"], vector["endings"], strict=True):
        assert next_game(done, len(players), vector["repeats"]) == number
        done.append(played(len(done), players, ending, game=number))
    assert next_game(done, len(players), vector["repeats"]) is None


@pytest.mark.parametrize("vector", VECTORS["pauses"])
def test_the_pauses_match_the_vectors(vector):
    names = ("failed_in_a_row", "failed", "failed_of")
    rules = LadderRules(**{name: vector[name] for name in names})
    failed = [mark == "1" for mark in vector["failed_starts"]]
    assert should_pause(failed, rules) is vector["pause"]
