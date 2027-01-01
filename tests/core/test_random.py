"""The seeds and random numbers against `specs/random`."""

import json
import struct
from collections import Counter
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from ergodiac.core.rng import Draw, Rng, chacha_block
from ergodiac.core.seeds import GameSeed, MasterSeed

VECTORS = json.loads(
    (Path(__file__).parents[2] / "specs/random/vectors.json").read_text(encoding="utf-8")
)
seeds = st.binary(min_size=32, max_size=32).map(lambda raw: GameSeed(raw.hex()))


def words_to_hex(words):
    return struct.pack("<16I", *words).hex()


def run(stream, op, args):
    """Call an operation in the way that the record of draws describes it."""
    match op, args:
        case "random", []:
            return stream.random()
        case "randint", [a, b]:
            return stream.randint(a, b)
        case "choice", [length]:
            return stream.choice(range(length))
        case "shuffle", [length]:
            items = list(range(length))
            stream.shuffle(items)
            return items
        case "sample", [length, k]:
            return stream.sample(range(length), k)
    raise AssertionError(op)


def test_block_function_matches_rfc_8439():
    vector = VECTORS["chacha20_rfc8439_block"]
    block = chacha_block(bytes.fromhex(vector["key"]), tuple(vector["words_12_to_15"]), 20)
    assert words_to_hex(block) == vector["output"]


def test_keystream_matches_the_published_chacha12_vector():
    blocks = [chacha_block(bytes(32), (number, 0, 0, 0), 12) for number in range(2)]
    assert "".join(map(words_to_hex, blocks)) == VECTORS["keystream_zero_key"]


@pytest.mark.parametrize("vector", VECTORS["matches"], ids=lambda vector: vector["stream"])
def test_seeds_match_the_vectors(vector):
    master = MasterSeed(vector["master_seed"])
    assert master.game_seed().hex == vector["game_seed"]
    assert {seat: master.bot_seed(int(seat)) for seat in vector["bot_seeds"]} == vector["bot_seeds"]
    assert master.game_seed().stream_key(vector["stream"]).hex() == vector["stream_key"]


@pytest.mark.parametrize("vector", VECTORS["matches"], ids=lambda vector: vector["stream"])
def test_draws_match_the_vectors(vector):
    stream = Rng(GameSeed(vector["game_seed"])).stream(vector["stream"])
    expected = [(int(draw) >> 11) * 2**-53 for draw in vector["first_draws"]]
    assert [stream.random() for _ in expected] == expected


def test_a_long_stream_goes_on_block_by_block():
    seed = GameSeed("0" * 64)
    stream = Rng(seed).stream("deck")
    for number in range(40):
        words = chacha_block(seed.stream_key("deck"), (number, 0, 0, 0), 12)
        draws = struct.unpack("<8Q", struct.pack("<16I", *words))
        assert [stream.random() for _ in draws] == [(draw >> 11) * 2**-53 for draw in draws]


@pytest.mark.parametrize("vector", VECTORS["matches"], ids=lambda vector: vector["stream"])
def test_operations_match_the_vectors(vector):
    rng = Rng(GameSeed(vector["game_seed"]))
    stream = rng.stream(vector["stream"])
    results = [run(stream, entry["op"], entry["args"]) for entry in vector["operations"]]
    assert results == [entry["value"] for entry in vector["operations"]]
    recorded = [
        {"stream": draw.stream, "op": draw.op, "args": list(draw.args), "value": draw.value}
        for draw in rng.take_record()
    ]
    assert json.loads(json.dumps(recorded)) == vector["operations"]


@given(seeds, st.lists(st.sampled_from(["deck", "dice"]), max_size=12))
def test_streams_do_not_affect_each_other(seed, order):
    mixed = Rng(seed)
    together = {"deck": [], "dice": []}
    for name in order:
        together[name].append(mixed.stream(name).random())
    for name, values in together.items():
        alone = Rng(seed).stream(name)
        assert values == [alone.random() for _ in values]


@given(seeds, st.integers(1 - 2**53, 2**53 - 1), st.integers(0, 2**53 - 1))
def test_randint_stays_in_range(seed, a, width):
    b = min(a + width, 2**53 - 1)
    assert a <= Rng(seed).stream("x").randint(a, b) <= b


@given(seeds, st.lists(st.text(max_size=3), max_size=20), st.data())
def test_shuffle_and_sample_only_rearrange(seed, items, data):
    stream = Rng(seed).stream("x")
    k = data.draw(st.integers(0, len(items)))
    chosen = stream.sample(items, k)
    assert len(chosen) == k
    assert Counter(chosen) <= Counter(items)
    shuffled = list(items)
    stream.shuffle(shuffled)
    assert Counter(shuffled) == Counter(items)


def test_a_draw_above_the_limit_is_drawn_again():
    vector = VECTORS["rejection"]
    stream = Rng(GameSeed(vector["game_seed"])).stream(vector["stream"])
    a, b = vector["args"]
    assert int(vector["first_draw"]) >= 2**64 - 2**64 % (b - a + 1)
    assert stream.randint(a, b) == vector["value"]


def test_the_record_of_a_shuffle_holds_positions_not_items():
    rng = Rng(GameSeed("1" * 64))
    before = ["ace", "king", "queen", "jack", "ten"]
    after = list(before)
    rng.stream("deck").shuffle(after)
    (draw,) = rng.take_record()
    assert isinstance(draw.value, tuple)
    assert [before[position] for position in draw.value] == after != before


@pytest.mark.parametrize(
    "call",
    [
        lambda stream: stream.shuffle((1, 2, 3)),
        lambda stream: stream.randint(0.5, 3.2),
        lambda stream: stream.randint(0, 3.0),
        lambda stream: stream.sample([1, 2], k=True),
        lambda stream: stream.sample([1, 2], 1.0),
    ],
)
def test_wrong_types_use_no_draws(call):
    rng = Rng(GameSeed("0" * 64))
    with pytest.raises(TypeError):
        call(rng.stream("x"))
    assert rng.stream("x").random() == Rng(GameSeed("0" * 64)).stream("x").random()


def test_every_order_of_three_cards_is_equally_likely():
    stream = Rng(GameSeed("5" * 64)).stream("deck")
    orders = Counter()
    for _ in range(6000):
        cards = [1, 2, 3]
        stream.shuffle(cards)
        orders[tuple(cards)] += 1
    # Chi-squared with 5 degrees of freedom passes 20.5 once in 1,000 seeds. The seed is fixed.
    assert len(orders) == 6
    assert sum((count - 1000) ** 2 / 1000 for count in orders.values()) < 20.5


def test_the_record_keeps_the_order_of_calls_across_streams():
    rng = Rng(GameSeed("0" * 64))
    rng.stream("b").choice("xyz")
    rng.stream("a").random()
    first = rng.take_record()
    assert [(draw.stream, draw.op) for draw in first] == [("b", "choice"), ("a", "random")]
    assert rng.take_record() == ()
    assert isinstance(first[0], Draw)


@pytest.mark.parametrize(
    "call",
    [
        lambda stream: stream.randint(2, 1),
        lambda stream: stream.randint(1, 2**53),
        lambda stream: stream.randint(-(2**53), -1),
        lambda stream: stream.randint(-1, 2**53 - 1),
        lambda stream: stream.randint(-2, 2**53 - 1),
        lambda stream: stream.randint(9, 2**53 + 1),
        lambda stream: stream.randint(-(2**53) - 1, -9),
        lambda stream: stream.choice([]),
        lambda stream: stream.sample([1, 2], 3),
        lambda stream: stream.sample([1, 2], -1),
    ],
)
def test_wrong_arguments_are_an_error_and_use_no_draws(call):
    rng = Rng(GameSeed("0" * 64))
    with pytest.raises(ValueError, match=r"randint|choice|choose"):
        call(rng.stream("x"))
    assert rng.take_record() == ()
    assert rng.stream("x").random() == Rng(GameSeed("0" * 64)).stream("x").random()


@pytest.mark.parametrize("name", ["", "Deck", "a b", "é", "x" * 65, "deck\n"])
def test_bad_stream_names_are_refused(name):
    with pytest.raises(ValueError, match="stream names"):
        Rng(GameSeed("0" * 64)).stream(name)


@pytest.mark.parametrize("text", ["", "0" * 63, "0" * 65, "G" * 64, "A" * 64, "0" * 64 + "\n"])
@pytest.mark.parametrize("kind", [GameSeed, MasterSeed])
def test_bad_seeds_are_refused_without_showing_them(kind, text):
    with pytest.raises(ValueError, match="64 lower-case") as error:
        kind(text)
    assert not text or text not in str(error.value)


@pytest.mark.parametrize("seat", [-1, True, 1.0])
def test_a_wrong_seat_is_refused(seat):
    with pytest.raises(ValueError, match="count from 0"):
        MasterSeed("0" * 64).bot_seed(seat)


def test_an_unknown_algorithm_is_refused():
    with pytest.raises(ValueError, match="unknown random algorithm: pcg64 1"):
        Rng(GameSeed("0" * 64, algorithm="pcg64"))
    with pytest.raises(ValueError, match="unknown random algorithm: chacha12 0"):
        Rng(GameSeed("0" * 64, algorithm_version=0))


def test_secrets_do_not_appear_when_printed():
    master = MasterSeed.generate()
    assert master.hex not in repr(master)
    assert master.game_seed().hex not in repr(master.game_seed())
    assert master != MasterSeed.generate()
