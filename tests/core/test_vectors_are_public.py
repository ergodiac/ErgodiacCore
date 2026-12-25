"""Every value in `specs/random/vectors.json` comes from a public input.

The secret scanner skips two fields of that file, so this check takes its place. It rebuilds the
whole file from inputs that anyone can see are made up. A real seed or key has nowhere to be.
"""

import json
import re
import struct
import tomllib
from pathlib import Path

from ergodiac.core.rng import Rng, chacha_block
from ergodiac.core.seeds import GameSeed, MasterSeed

ROOT = Path(__file__).parents[2]
TEXT = (ROOT / "specs/random/vectors.json").read_text(encoding="utf-8")
# The first byte of each master seed, and the match's stream. Each later byte is 7 more.
MATCHES = [(0x00, "deck"), (0x01, "dice.main"), (0xFF, "a_0")]
SEATS = [0, 1, 10]
OPERATIONS = {"random", "randint", "choice", "shuffle", "sample"}


def unique(pairs):
    """Refuse a repeated key, because its first value would be hidden from this check."""
    assert len({key for key, _ in pairs}) == len(pairs)
    return dict(pairs)


def block(key, number, tail=(0, 0, 0), rounds=12):
    return struct.pack("<16I", *chacha_block(key, (number, *tail), rounds))


def draws(game_seed, stream, count):
    key = GameSeed(game_seed).stream_key(stream)
    stream_bytes = b"".join(block(key, number) for number in range(count // 8 + 1))
    return [str(draw) for draw in struct.unpack_from(f"<{count}Q", stream_bytes)]


def operations(game_seed, entries):
    """Run the listed calls again. Only the call is taken from the file, never the result."""
    rng = Rng(GameSeed(game_seed))
    for entry in entries:
        op, args = entry["op"], entry["args"]
        assert op in OPERATIONS
        assert all(type(arg) is int for arg in args)
        call = getattr(rng.stream(entry["stream"]), op)
        if op in {"random", "randint"}:
            call(*args)
        else:
            call(list(range(args[0])), *args[1:])
    return [
        {"stream": draw.stream, "op": draw.op, "args": draw.args, "value": draw.value}
        for draw in rng.take_record()
    ]


def match(first, stream, given):
    master = MasterSeed(bytes((first + 7 * i) % 256 for i in range(32)).hex())
    game = master.game_seed()
    assert {entry["stream"] for entry in given["operations"]} == {stream}
    return {
        "master_seed": master.hex,
        "game_seed": game.hex,
        "bot_seeds": {str(seat): master.bot_seed(seat) for seat in SEATS},
        "stream": stream,
        "stream_key": game.stream_key(stream).hex(),
        "first_draws": draws(game.hex, stream, 20),
        "operations": operations(game.hex, given["operations"]),
    }


def test_every_value_is_rebuilt_from_public_inputs():
    given = json.loads(TEXT, object_pairs_hook=unique)
    counting, tail = bytes(range(32)), (0x09000000, 0x4A000000, 0)
    matches = [
        match(first, stream, entry)
        for (first, stream), entry in zip(MATCHES, given["matches"], strict=True)
    ]
    game_seed, stream, args = matches[0]["game_seed"], "r8478", [0, 9002803354665471]
    expected = {
        "algorithm": "chacha12",
        "algorithm_version": 1,
        "keystream_zero_key": (block(bytes(32), 0) + block(bytes(32), 1)).hex(),
        "chacha20_rfc8439_block": {
            "key": counting.hex(),
            "words_12_to_15": [1, *tail],
            "output": block(counting, 1, tail, 20).hex(),
        },
        "matches": matches,
        "rejection": {
            "game_seed": game_seed,
            "stream": stream,
            "args": args,
            "first_draw": draws(game_seed, stream, 1)[0],
            "value": Rng(GameSeed(game_seed)).stream(stream).randint(*args),
        },
    }
    assert given == json.loads(json.dumps(expected))


def test_the_exception_covers_only_the_two_fields():
    config = tomllib.loads((ROOT / ".gitleaks.toml").read_text(encoding="utf-8"))
    assert config.keys() == {"extend", "allowlists"}
    assert config["extend"] == {"useDefault": True}
    (exception,) = config["allowlists"]
    assert exception["targetRules"] == ["generic-api-key"]
    assert exception["condition"] == "AND"
    assert exception["paths"] == [r"^specs/random/vectors\.json$"]
    (pattern,) = exception["regexes"]
    excepted = [line for line in TEXT.splitlines() if re.search(pattern, line)]
    names = [line.split('"')[1] for line in excepted]
    assert names == ["keystream_zero_key", *["stream_key"] * len(MATCHES)]
