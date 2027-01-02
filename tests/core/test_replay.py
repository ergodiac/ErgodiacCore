"""Replays: writing, reading, damage, and copies for others to see."""

import gzip
import hashlib
import io
import json
import zlib
from dataclasses import replace
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from ergodiac.core import replay_file
from ergodiac.core.hidden import hidden
from ergodiac.core.replay import (
    Audience,
    DrawRecord,
    Footer,
    Header,
    Replay,
    ReplayError,
    Result,
    Seeds,
    Step,
    publish,
)
from ergodiac.core.replay_file import (
    MAX_FILE,
    MAX_LINE,
    MAX_STEPS,
    MAX_TOTAL_VALUES,
    MAX_VALUES,
    ReplayWriter,
    compress,
    read_replay,
    write_replay,
)
from ergodiac.core.rng import Rng
from ergodiac.core.seeds import MasterSeed

EXAMPLE = Path(__file__).parents[2] / "specs" / "replay" / "example.jsonl"
SEED = "5a" * 32
SPECTATOR = Audience(kind="spectator")
VIEWERS = [SPECTATOR, Audience(kind="player", seat=0)]


class Kept(io.BytesIO):
    """A file whose bytes can still be read after it is closed."""

    data = b""

    def close(self):
        if not self.closed:
            self.data = self.getvalue()
        super().close()


def save(replay: Replay) -> bytes:
    file = Kept()
    write_replay(replay, file)
    return file.data


def load(data: bytes) -> Replay:
    return read_replay(io.BytesIO(data))


def records(replay: Replay):
    return replay.header, replay.steps, replay.result, replay.seeds


def record(kind, **fields):
    return kind.model_validate_json(json.dumps(fields))


HEADER = {
    "match_id": "m1",
    "created_at": "2030-01-02T03:04:05Z",
    "engine_version": "0.1.0",
    "protocol": 1,
    "game": {"name": "pairs", "version": "1.0.0", "rules_version": 1},
    "config": {"note": None},
    "players": [{"name": name, "version_hash": name * 64} for name in "abc"],
    "clock": {"mode": "wall_clock", "handshake_ms": 1, "per_move_ms": 2, "bank_ms": 3},
    "random": {"algorithm": "chacha12", "algorithm_version": 1},
    "ranked": True,
}
RESULT = {"status": "completed", "outcome": {"scores": [1, 0, 0], "reason": "done"}}

# Other languages change larger integers, so they are refused.
integers = st.integers(1 - 2**53, 2**53 - 1)
json_values = st.recursive(
    st.none()
    | st.booleans()
    | integers
    | st.floats(allow_nan=False, allow_infinity=False)
    # Halves of a surrogate pair cannot be written as UTF-8.
    | st.text(st.characters(codec="utf-8"), max_size=5),
    lambda inner: (
        st.lists(inner, max_size=3)
        | st.dictionaries(st.sampled_from(["a", "b", "\n", "\u2028"]), inner)
    ),
    max_leaves=5,
)


@st.composite
def secrets(draw):
    """What seat 0 and a spectator may not see in one step."""
    value = draw(json_values)
    return {
        "actions": {
            "action": draw(st.none() | st.just({"kind": "play", "card": value})),
            "reason": draw(st.none() | st.text("xyz", max_size=3)),
            "wall_ns": draw(st.none() | st.integers(0, 9)),
        },
        "events": draw(
            st.lists(
                st.fixed_dictionaries(
                    {
                        "kind": st.sampled_from(["drew", "peeked"]),
                        "payload": json_values,
                        "visible_to": st.sampled_from([[], [1], [1, 2]]),
                    }
                ),
                max_size=2,
            )
        ),
        "draws": draw(
            st.lists(
                st.fixed_dictionaries(
                    {
                        "stream": st.just("deck"),
                        "op": st.just("choice"),
                        "args": st.just([9]),
                        "value": st.integers(0, 8) | st.floats(0, 1) | st.just([1, 2]),
                    }
                ),
                max_size=2,
            )
        ),
        "hidden": hidden(value, draw(st.sampled_from([[], [1], [1, 2]]))),
        "witnesses": draw(st.sampled_from([[0], [0, 1], [0, 1, 2]])),
        "legal": draw(st.sampled_from([None, [{"kind": "pass"}], [{"kind": "play"}]])),
        "debug": draw(json_values),
        "observation": draw(json_values),
    }


def step(number: int, public, secret, own: int) -> Step:
    """Build a step from its public part, its secrets and what only seat 0 sees."""
    shared = {"kind": "met", "visible_to": secret["witnesses"], "payload": own}
    everyone = {"kind": "note", "visible_to": None, "payload": [public, secret["hidden"]]}
    return record(
        Step,
        step=number,
        actions=[
            {"seat": 0, "request_id": 1, "status": "ok", "action": {"kind": "pass"}},
            {"seat": 1, "request_id": 2, "status": "ok", **secret["actions"]},
        ],
        events=[*secret["events"], everyone, shared],
        draws=secret["draws"],
        state={"public": public, "own": hidden(own, [0]), "other": secret["hidden"]},
        requests=[
            {"request_id": 3, "seat": 0, "phase": "turn", "legal": [{"kind": "pass"}]},
            {
                "request_id": 4,
                "seat": 1,
                "phase": "turn",
                "legal": secret["legal"],
                "observation": secret["observation"],
            },
        ],
        over=False,
        debug=secret["debug"],
    )


def build(steps, seed: str | None, notes=()) -> Replay:
    return Replay(
        header=record(Header, **HEADER),
        steps=tuple(step(number, *parts) for number, parts in enumerate(steps)),
        result=record(Result, **RESULT, notes=notes),
        seeds=Seeds(master_seed=seed) if seed else None,
    )


seeds = st.none() | st.binary(min_size=32, max_size=32).map(bytes.hex)
steps = st.lists(st.tuples(json_values, secrets(), integers), max_size=3)


@st.composite
def pairs(draw):
    """Two replays that differ only in what seat 0 and a spectator may not see."""
    both = draw(st.lists(st.tuples(json_values, secrets(), secrets(), integers), max_size=3))
    has_seed = draw(st.booleans())
    return tuple(
        load(
            save(
                build(
                    [(public, (one, two)[side], own) for public, one, two, own in both],
                    draw(st.binary(min_size=32, max_size=32)).hex() if has_seed else None,
                    draw(st.lists(st.text("ab", max_size=3), max_size=2)),
                )
            )
        )
        for side in (0, 1)
    )


@given(steps, seeds)
def test_reading_gives_back_what_was_written(parts, seed):
    replay = build(parts, seed)
    back = load(save(replay))
    assert (back.verdict, back.problem) == ("complete", None)
    assert records(back) == records(replay)
    assert save(back) == save(replay)


@given(pairs(), st.sampled_from(VIEWERS), st.booleans())
def test_a_copy_does_not_depend_on_what_the_viewer_may_not_see(both, viewer, ask_for_seeds):
    copies = [publish(replay, viewer, reveal=False, seeds=ask_for_seeds) for replay in both]
    for copy, source in zip(copies, both, strict=True):
        assert copy.header is not None
        # The hash of a file that holds a random seed says nothing about the rest of it.
        assert copy.header.derived_from == (source.sha256 if source.seeds else None)
    texts = [save(copy) for copy in copies]
    if both[0].seeds:
        texts = [
            text.replace(f'"derived_from":"{source.sha256}",'.encode(), b"").partition(
                b'{"type":"footer"'
            )[0]
            for text, source in zip(texts, both, strict=True)
        ]
    assert texts[0] == texts[1]
    assert b"$hidden" not in texts[0]


@given(steps, seeds, st.sampled_from(VIEWERS), st.booleans())
def test_a_revealed_copy_shows_the_play_but_not_the_working(parts, seed, viewer, ask):
    source = load(save(build(parts, seed)))
    copy = publish(source, viewer, reveal=True, seeds=ask)
    assert load(save(copy)).verdict == "complete"
    assert copy.seeds == (source.seeds if ask else None)
    for before, after in zip(source.steps, copy.steps, strict=True):
        assert [a.action for a in after.actions] == [a.action for a in before.actions]
        assert [r.legal for r in after.requests] == [r.legal for r in before.requests]
        assert len(after.events) == len(before.events)
        assert "$hidden" not in json.dumps(after.state)
        assert (after.draws, after.debug) == ((), None)
        assert all(r.observation is None for r in after.requests)
        assert all(a.wall_ns is None and a.cpu_ns is None for a in after.actions)


@given(st.data())
def test_changing_a_byte_is_noticed(data):
    whole = bytearray(EXAMPLE.read_bytes())
    place = data.draw(st.integers(0, len(whole) - 1))
    whole[place] ^= data.draw(st.integers(1, 255))
    try:
        verdict = load(bytes(whole)).verdict
    except ReplayError:
        return  # The format or its version changed.
    assert verdict != "complete"


def test_a_file_cut_anywhere_is_incomplete():
    data = EXAMPLE.read_bytes()
    assert load(data).verdict == "complete"
    for end in range(len(data)):
        cut = load(data[:end])
        assert (cut.verdict, cut.sha256) == ("incomplete", None)


def test_a_compressed_file_cut_after_the_footer_is_damaged():
    whole = EXAMPLE.read_bytes()
    data = gzip.compress(whole, mtime=0)
    assert load(data).verdict == "complete"
    verdicts = []
    for end in range(len(data)):
        cut = load(data[:end])
        all_there = zlib.decompressobj(31).decompress(data[:end]) == whole
        assert (cut.verdict, cut.sha256) == ("damaged" if all_there else "incomplete", None)
        verdicts.append(cut.verdict)
    assert verdicts[-8:] == ["damaged"] * 8  # The trailer has 8 bytes.


@pytest.mark.parametrize("extra", [b"x", b"\x1f", b"\x1f\x8b", b"more than ten bytes"])
def test_bytes_after_a_compressed_file_are_damage(extra):
    replay = load(gzip.compress(EXAMPLE.read_bytes()) + extra)
    assert (replay.verdict, len(replay.steps)) == ("damaged", 2)


@given(st.binary(max_size=50), st.booleans())
def test_reading_rubbish_does_not_crash(rubbish, compressed):
    assert load((b"\x1f\x8b" if compressed else b"") + rubbish).verdict != "complete"


def sealed(lines) -> bytes:
    """Join lines and add a correct footer."""
    body = b"".join(json.dumps(line).encode() + b"\n" for line in lines)
    footer = Footer(records=len(lines), sha256=hashlib.sha256(body).hexdigest())
    return body + footer.model_dump_json().encode() + b"\n"


def example_lines():
    return [json.loads(line) for line in EXAMPLE.read_bytes().splitlines()[:-1]]


def test_the_example_is_complete_and_covers_every_record():
    replay = read_replay(EXAMPLE)
    assert (replay.verdict, len(replay.steps)) == ("complete", 2)
    assert save(replay) == EXAMPLE.read_bytes()
    assert replay.sha256 == json.loads(EXAMPLE.read_bytes().splitlines()[-1])["sha256"]
    assert replay.seeds is not None
    rng = Rng(MasterSeed(replay.seeds.master_seed).game_seed())
    rng.stream("deck").shuffle(["Ah", "2c", "Kd", "7h"])
    assert replay.steps[0].draws == tuple(DrawRecord.of(draw) for draw in rng.take_record())


def test_what_a_newer_version_adds_is_ignored():
    lines = example_lines()
    for line in lines:
        line["new"] = {"x": 1}
    lines[0]["clock"]["new"] = 1
    lines[1]["format"] = "other"
    lines[1]["requests"][0]["legal"][0]["new"] = 1
    lines[-2]["outcome"]["new"] = 1
    lines.insert(2, {"type": "chat", "text": "hello"})
    replay = load(sealed(lines))
    assert replay.verdict == "complete"
    assert records(replay) == records(read_replay(EXAMPLE))


def test_a_rule_of_an_unknown_kind_damages_the_file_and_a_new_part_does_not():
    lines = example_lines()
    rule = lines[1]["requests"][0]["legal"][0]
    rule["fields"] = {"x": {"min": 0, "max": 1, "new": 1}}
    replay = load(sealed(lines))
    assert (replay.verdict, len(replay.steps)) == ("complete", 2)
    rule["fields"] = {"x": {"new": 1}}
    replay = load(sealed(lines))
    assert (replay.verdict, len(replay.steps)) == ("damaged", 0)


def test_unknown_names_can_be_read():
    lines = example_lines()
    lines[0]["clock"]["mode"] = "sand_glass"
    lines[2]["actions"][0]["status"] = "asleep"
    lines[-2]["status"] = "replayed"
    assert load(sealed(lines)).verdict == "complete"


@pytest.mark.parametrize(
    ("field", "value"),
    [("format", "other"), ("format_version", 2), ("frame_encoding", "delta")],
)
def test_an_unknown_format_is_refused(field, value):
    lines = example_lines()
    lines[0][field] = value
    with pytest.raises(ReplayError, match="cannot read"):
        load(sealed(lines))


@pytest.mark.parametrize(
    "header",
    [
        {"format_version": 2},
        {"format_version": "2"},
        {"format_version": True},
        {"format": None},
        {"format_version": 2, "players": 5, "frame_encoding": ["x"], "big": 2**60},
    ],
)
def test_an_unknown_version_is_refused_whatever_else_is_there(header):
    with pytest.raises(ReplayError, match="cannot read"):
        load(sealed([{"type": "header"} | header]))


@pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity", "1e999", str(2**53)])
def test_a_number_that_languages_read_differently_is_damage(number):
    for kind in ("step", "new"):
        lines = example_lines()
        lines.insert(1, {"type": kind, "step": 0, "state": ["HERE"], "over": False})
        body = sealed(lines).replace(b'"HERE"', number.encode())
        replay = load(body)
        assert (replay.verdict, replay.steps) == ("damaged", ())
        assert replay.problem is not None
        assert replay.problem.startswith("line 2: ")


def test_a_wrong_count_in_the_footer_is_damage():
    data = EXAMPLE.read_bytes()
    replay = load(data.replace(b'"records":5', b'"records":4'))
    assert (replay.verdict, replay.sha256) == ("damaged", None)
    assert replay.problem == "line 6: the footer does not match the file"


@pytest.mark.parametrize(
    "order",
    [
        [1],
        [0, 0],
        [0, 2],
        [0, 1, 1],
        [0, 3, 2],
        [0, 1, 4],
        [0, 3, 3],
        [0, 3, 4, 4],
        [0, 1],
        [0, 1, 1, 3, 4],
    ],
)
def test_the_wrong_order_is_damage(order):
    lines = example_lines()
    replay = load(sealed([lines[place] for place in order]))
    assert replay.verdict == "damaged"


@pytest.mark.parametrize("line", [{}, [], 1])
def test_a_line_without_a_type_is_damage(line):
    lines = example_lines()
    lines.insert(1, line)
    assert load(sealed(lines)).verdict == "damaged"


def test_an_unknown_record_cannot_come_before_the_header():
    replay = load(sealed([{"type": "chat"}, *example_lines()]))
    assert replay.problem == "line 1: the first record is not a header"


def test_records_before_the_damage_are_kept():
    lines = EXAMPLE.read_bytes().splitlines(keepends=True)
    replay = load(b"".join([*lines[:2], b'{"type":"step","state":"SECRET"}\n', *lines[3:]]))
    assert (replay.verdict, len(replay.steps)) == ("damaged", 1)
    assert replay.problem is not None
    assert "SECRET" not in replay.problem


def test_data_after_the_footer_is_damage():
    assert load(EXAMPLE.read_bytes() + b"x").verdict == "damaged"
    assert load(EXAMPLE.read_bytes() + b"{}\n").verdict == "damaged"


def test_large_files_are_refused():
    for data in (b"x" * 1001, gzip.compress(b"x" * 10**6)):
        with pytest.raises(ReplayError, match="line is over 1000 bytes"):
            read_replay(io.BytesIO(data), max_line=1000)
    with pytest.raises(ReplayError, match="line is over 4194304 bytes"):
        load(gzip.compress(b"x" * (MAX_LINE + 1)))
    with pytest.raises(ReplayError, match="is over 500 bytes"):
        read_replay(EXAMPLE, max_bytes=500)


def test_the_exact_limits_are_allowed():
    data = EXAMPLE.read_bytes()
    longest = max(len(line) for line in data.splitlines(keepends=True))
    for packed in (data, gzip.compress(data)):
        replay = read_replay(io.BytesIO(packed), max_bytes=len(data), max_line=longest)
        assert replay.verdict == "complete"
        with pytest.raises(ReplayError, match="the replay is over"):
            read_replay(io.BytesIO(packed), max_bytes=len(data) - 1)
        with pytest.raises(ReplayError, match="a line is over"):
            read_replay(io.BytesIO(packed), max_line=longest - 1)


@pytest.mark.parametrize("item", [b"[],", b"{},", b"0,"])
def test_a_line_with_too_many_values_is_refused(item):
    line = b'{"type":"new","x":[' + item * MAX_VALUES + b"0]}\n"
    with pytest.raises(ReplayError, match="more than 200000 values"):
        load(EXAMPLE.read_bytes().splitlines(keepends=True)[0] + line)


def test_a_line_with_exactly_as_many_values_as_allowed_is_read():
    line = b'{"type":"new","x":"' + b"," * (MAX_VALUES - 2) + b'"}\n'
    replay = load(EXAMPLE.read_bytes().splitlines(keepends=True)[0] + line)
    assert (replay.verdict, replay.problem) == ("incomplete", None)


def test_the_exact_number_of_values_in_a_file_is_allowed(monkeypatch):
    data = EXAMPLE.read_bytes()
    values = sum(map(data.count, (b",", b"[", b"{")))
    monkeypatch.setattr(replay_file, "MAX_TOTAL_VALUES", values)
    assert load(data).verdict == "complete"
    monkeypatch.setattr(replay_file, "MAX_TOTAL_VALUES", values - 1)
    with pytest.raises(ReplayError, match="values"):
        load(data)


def test_the_largest_file_is_as_the_specification_says():
    assert MAX_FILE == 134_217_728


def test_many_empty_compressed_parts_are_refused():
    whole = gzip.compress(EXAMPLE.read_bytes())
    assert load(gzip.compress(b"") * 3 + whole).verdict == "complete"
    with pytest.raises(ReplayError, match="much larger than what is in it"):
        read_replay(io.BytesIO(gzip.compress(b"") * 60_000 + whole), max_line=2000)


def test_a_large_file_that_hardly_compresses_is_read():
    header = EXAMPLE.read_bytes().splitlines(keepends=True)[0]
    lines = [
        b'{"type":"new","x":"%s"}\n' % hashlib.shake_256(b"%d" % number).hexdigest(40_000).encode()
        for number in range(40)
    ]
    packed = gzip.compress(header + b"".join(lines), compresslevel=1)
    assert len(packed) > 3 << 19
    replay = read_replay(io.BytesIO(packed), max_line=100_000)
    assert (replay.verdict, replay.problem) == ("incomplete", None)


def test_the_seed_is_written_only_after_the_result():
    file = Kept()
    source = build([({}, example_secret(), 1)], SEED)
    assert source.header
    assert source.result
    writer = ReplayWriter(file, source.header)
    writer.write(source.steps[0])
    assert load(file.getvalue()).verdict == "incomplete"
    assert SEED.encode() not in file.getvalue()
    writer.finish(source.result, source.seeds)
    before, _, after = file.getvalue().partition(b'{"type":"result"')
    assert SEED.encode() not in before
    assert SEED.encode() in after
    assert SEED not in repr(source)
    with pytest.raises(ReplayError, match="cannot come after a footer"):
        writer.write(source.steps[0])


def example_secret():
    return {
        "actions": {"action": None},
        "events": [],
        "draws": [],
        "hidden": hidden("Ah", [1]),
        "witnesses": [0],
        "legal": None,
        "debug": None,
        "observation": None,
    }


ACTION = {"seat": 1, "request_id": 1, "status": "ok", "action": {"kind": "a"}}


def simple(number=0, **fields) -> Step:
    return Step.model_validate({"step": number, "state": {}, "over": False} | fields)


@pytest.mark.parametrize(
    "bad",
    [
        simple(1),
        simple(state={"$hidden": 1}),
        simple(state=hidden(1, [3])),
        simple(state={"$redacted": True}),
        simple(state="\ud800"),
        simple(events=({"kind": "a", "payload": 1, "visible_to": (3,)},)),
        simple(events=({"kind": "a", "payload": 1, "visible_to": (9,)},)),
        simple(events=({"kind": "a", "payload": {"$x": 1}, "visible_to": None},)),
        simple(requests=({"request_id": 1, "seat": 3, "phase": "a"},)),
        simple(actions=({"seat": 3, "request_id": 1, "status": "ok", "action": None},)),
        simple(state=2**53),
        simple(debug=[2**53]),
        simple().model_copy(update={"debug": float("inf")}),
        simple().model_copy(update={"debug": float("nan")}),
        simple(state=[0] * (MAX_VALUES + 1)),
        simple(state="x" * MAX_LINE),
    ],
)
def test_a_wrong_step_is_not_written(bad):
    file = Kept()
    writer = ReplayWriter(file, record(Header, **HEADER))
    before = file.getvalue()
    with pytest.raises(ValueError, match=r"."):
        writer.write(bad)
    assert file.getvalue() == before
    writer.write(simple())


def test_a_number_that_json_lacks_is_refused():
    with pytest.raises(ValueError, match="finite"):
        simple(state=[float("nan")])


def test_a_full_replay_can_still_be_finished():
    file = Kept()
    with ReplayWriter(file, record(Header, **HEADER), max_bytes=2000) as writer:
        writer.write(simple())
        with pytest.raises(ReplayError, match="limit of 2000 bytes"):
            writer.write(simple(1, state="x" * 2000))
        writer.finish(record(Result, status="void", outcome=None))
    replay = load(file.data)
    assert (replay.verdict, len(replay.steps)) == ("complete", 1)


def test_a_writer_says_how_much_room_is_left():
    file = Kept()
    writer = ReplayWriter(file, record(Header, **HEADER), max_bytes=5000)
    size, values = writer.bytes_left, writer.values_left
    before = len(file.getvalue())
    assert size == 5000 - before
    writer.write(simple(state=[1, 2, 3]))
    line = file.getvalue()[before:]
    assert writer.bytes_left == size - len(line)
    assert writer.values_left == values - sum(map(line.count, (b",", b"[", b"{")))


@pytest.mark.parametrize("reveal", [False, True])
def test_what_a_game_failed_on_is_only_for_the_organiser(reveal):
    source = read_replay(EXAMPLE)
    result = record(
        Result, status="void", outcome=None, stopped="step_limit", last_actions=[ACTION]
    )
    full = load(save(replace(source, result=result)))
    assert full.result == result
    copy = publish(full, SPECTATOR, reveal=reveal, seeds=False).result
    assert copy is not None
    assert (copy.last_actions, copy.stopped) == (None, "step_limit")
    for kind in ("spectator", "analyst"):
        writer = ReplayWriter(Kept(), record(Header, **HEADER, audience={"kind": kind}))
        with pytest.raises(ReplayError, match="holds last_actions"):
            writer.finish(result)


def test_many_lines_cannot_add_up_to_too_many_values():
    header = EXAMPLE.read_bytes().splitlines(keepends=True)[0]
    line = b'{"type":"new","x":"' + b"," * (MAX_VALUES - 10) + b'"}\n'  # Text counts too.
    packed = gzip.compress(header + line * (MAX_TOTAL_VALUES // MAX_VALUES + 1))
    with pytest.raises(ReplayError, match="more than 10000000 values"):
        read_replay(io.BytesIO(packed))


def test_a_writer_keeps_room_for_the_values_of_the_ending():
    file = Kept()
    full = MAX_VALUES - 100
    with ReplayWriter(file, record(Header, **HEADER)) as writer:
        number = (MAX_TOTAL_VALUES - 2 * MAX_VALUES) // full
        for place in range(number):
            writer.write(simple(place, state="," * full))
        with pytest.raises(ReplayError, match="more values than its limit"):
            writer.write(simple(number, state="," * full))
        writer.finish(record(Result, **RESULT, notes=["," * full]), Seeds(master_seed=SEED))
    replay = load(file.data)
    assert (replay.verdict, len(replay.steps)) == ("complete", number)


def test_what_the_writer_accepts_can_be_read():
    assert MAX_STEPS + MAX_LINE < MAX_FILE
    file = Kept()
    header = record(Header, **HEADER)
    empty = len(simple().model_dump_json(exclude_none=True)) + 1
    with ReplayWriter(file, header) as writer:
        with pytest.raises(ReplayError, match="line is over 4194304 bytes"):
            writer.write(simple(state="x" * (MAX_LINE - empty + 1)))
        number = MAX_STEPS // MAX_LINE
        for place in range(number):
            writer.write(simple(place, state="x" * (MAX_LINE - empty - 1)))
        with pytest.raises(ReplayError, match="larger than its limit"):
            writer.write(simple(number, state="x" * (MAX_LINE - empty - 1)))
        writer.finish(
            record(Result, **RESULT, notes=["x" * (MAX_LINE - 1000)]), Seeds(master_seed=SEED)
        )
    assert MAX_FILE - 2 * MAX_LINE < len(file.data) <= MAX_FILE
    replay = load(file.data)
    assert (replay.verdict, len(replay.steps)) == ("complete", number)


def test_the_exact_size_limit_of_a_writer():
    header = record(Header, **HEADER)
    file = Kept()
    writer = ReplayWriter(file, header)
    writer.write(simple())
    size = len(file.getvalue())
    ReplayWriter(Kept(), header, max_bytes=size).write(simple())
    with pytest.raises(ReplayError, match="larger than its limit"):
        ReplayWriter(Kept(), header, max_bytes=size - 1).write(simple())


def test_the_exact_number_of_values_of_a_writer(monkeypatch):
    header = record(Header, **HEADER)
    file = Kept()
    ReplayWriter(file, header).write(simple())
    values = sum(map(file.getvalue().count, (b",", b"[", b"{")))
    monkeypatch.setattr(replay_file, "MAX_STEP_VALUES", values)
    ReplayWriter(Kept(), header).write(simple())
    monkeypatch.setattr(replay_file, "MAX_STEP_VALUES", values - 1)
    with pytest.raises(ReplayError, match="more values than its limit"):
        ReplayWriter(Kept(), header).write(simple())


def test_text_is_written_as_utf_8_without_escapes():
    file = Kept()
    ReplayWriter(file, record(Header, **HEADER)).write(simple(state="é漢"))
    assert "é漢".encode() in file.getvalue()


@pytest.mark.parametrize(
    "bad",
    [
        {"outcome": {"scores": [1, 0], "reason": "done"}},
        {"outcome": {"scores": [1, 0, 0, 0], "reason": "done"}},
        {"outcome": None, "faults": [{"seat": 3, "code": "crash"}]},
        {"outcome": None, "faults": [{"seat": 9, "code": "crash"}]},
        {"outcome": None, "last_actions": [{**ACTION, "seat": 3}]},
        {"outcome": None, "last_actions": [{**ACTION, "seat": 9}]},
    ],
)
def test_a_result_fits_the_players(bad):
    file = Kept()
    writer = ReplayWriter(file, record(Header, **HEADER))
    before = file.getvalue()
    with pytest.raises(ReplayError, match=r"one score for each|names a seat"):
        writer.finish(record(Result, status="void", **bad))
    assert file.getvalue() == before
    fault = {"seat": 2, "code": "crash"}
    writer.finish(record(Result, **RESULT, faults=[fault, {"seat": None, "code": "engine"}]))
    assert load(file.getvalue()).verdict == "complete"


def test_nothing_is_added_after_a_failed_write():
    class Full(io.BytesIO):
        def flush(self):
            if b'"step":0' in self.getvalue():
                raise OSError

    writer = ReplayWriter(Full(), record(Header, **HEADER))
    with pytest.raises(OSError, match=r"^$"):
        writer.write(simple())
    with pytest.raises(ReplayError, match="earlier write failed"):
        writer.write(simple())


def test_compression_is_repeatable(tmp_path):
    names = [tmp_path / "a.jsonl.gz", tmp_path / "b.gz"]
    for name in names:
        compress(EXAMPLE, name)
    assert names[0].read_bytes() == names[1].read_bytes()
    assert read_replay(names[0]) == read_replay(EXAMPLE)


def test_a_copy_for_a_player():
    copy = publish(read_replay(EXAMPLE), VIEWERS[1], reveal=False, seeds=True)
    first, second = copy.steps
    assert first.state == {
        "hands": [["7h"], [{"$redacted": True}]],
        "deck": [{"$redacted": True}, {"$redacted": True}],
    }
    assert [event.payload for event in first.events] == [{"card": "7h"}]
    assert second.actions[0].action == {"kind": "play", "card": "7h"}
    assert second.actions[0].wall_ns is None
    assert (first.draws, copy.seeds) == ((), None)


@pytest.mark.parametrize(
    "audience", [Audience(kind="organiser"), Audience(kind="player", seat=2), Audience(kind="new")]
)
def test_a_copy_needs_a_known_audience(audience):
    with pytest.raises(ReplayError, match="spectator or for a player"):
        publish(read_replay(EXAMPLE), audience, reveal=False, seeds=False)


def test_only_a_sound_organisers_copy_is_published():
    source = read_replay(EXAMPLE)
    copy = publish(source, SPECTATOR, reveal=False, seeds=False)
    damaged = load(EXAMPLE.read_bytes() + b"x")
    for wrong in (copy, damaged, load(b"")):
        with pytest.raises(ReplayError, match="undamaged organiser's copy"):
            publish(wrong, SPECTATOR, reveal=True, seeds=False)


MARKER = hidden("SECRET", [1])


@pytest.mark.parametrize(
    ("line", "path"),
    [
        (0, ["config", "a"]),
        (0, ["supervisor"]),
        (1, ["requests", 0, "legal", 0, "fields", "card", "options", 0]),
        (2, ["actions", 0, "action", "card"]),
        (3, ["outcome", "detail", "a"]),
    ],
)
def test_a_marker_that_would_not_be_masked_is_refused(line, path):
    lines = example_lines()
    place = lines[line]
    for part in path[:-1]:
        place = place[part]
    place[path[-1]] = MARKER
    kind = (Header, Step, Step, Result)[line]
    with pytest.raises(ValueError, match="reserved"):
        record(kind, **lines[line])
    replay = load(sealed(lines))
    assert replay.verdict == "damaged"
    assert "SECRET" not in str(replay.problem)


@pytest.mark.parametrize("reveal", [False, True])
def test_a_marker_that_escaped_the_checks_is_not_published(reveal):
    source = read_replay(EXAMPLE)
    assert source.header
    assert source.result
    assert source.result.outcome
    step = source.steps[1]
    action = step.actions[0].model_copy(update={"action": {"card": MARKER}})
    outcome = source.result.outcome.model_copy(update={"detail": {"a": [MARKER]}})
    for change in (
        {"header": source.header.model_copy(update={"config": {"a": MARKER}})},
        {"steps": (source.steps[0], step.model_copy(update={"actions": (action,)}))},
        {"result": source.result.model_copy(update={"outcome": outcome})},
    ):
        bad = replace(source, **change)
        with pytest.raises(ReplayError, match="still holds a marker"):
            publish(bad, VIEWERS[1], reveal=reveal, seeds=False)


def test_a_match_without_a_result_is_not_revealed():
    source = replace(read_replay(EXAMPLE), result=None, seeds=None, verdict="incomplete")
    with pytest.raises(ReplayError, match="cannot be revealed"):
        publish(source, SPECTATOR, reveal=True, seeds=False)
    assert publish(source, SPECTATOR, reveal=False, seeds=False).result is None


@pytest.mark.parametrize(
    "viewer",
    # A reader accepts kinds that it does not know, and only `organiser` may hold secrets.
    [{"kind": "spectator"}, {"kind": "player", "seat": 0}, {"kind": "analyst"}],
)
@pytest.mark.parametrize(
    "secret",
    [
        {"draws": [{"stream": "deck", "op": "choice", "args": [4], "value": 1}]},
        {"debug": "SECRET"},
        {"requests": [{"request_id": 1, "seat": 0, "phase": "play", "observation": 1}]},
        {"state": MARKER},
        {"events": [{"kind": "dealt", "payload": MARKER, "visible_to": None}]},
        None,
    ],
)
def test_a_published_copy_holds_nothing_for_the_organiser(viewer, secret):
    header = HEADER | {"type": "header", "audience": viewer}
    plain = {"type": "step", "step": 0, "state": {}, "over": True}
    lines = [header, plain | (secret or {}), {"type": "result"} | RESULT]
    if secret is None:
        lines.append({"type": "seeds", "master_seed": SEED})
    assert load(sealed([header, plain, lines[2]])).verdict == "complete"
    assert load(sealed(lines)).verdict == "damaged"
    file = Kept()
    writer = ReplayWriter(file, record(Header, **header))
    if secret is not None:
        with pytest.raises(ReplayError, match="published copy"):
            writer.write(record(Step, **lines[1]))
    before = file.getvalue()
    if secret is None:
        with pytest.raises(ReplayError, match="holds seeds"):
            writer.finish(record(Result, **RESULT), Seeds(master_seed=SEED))
    assert file.getvalue() == before


def test_a_copy_with_a_hidden_marker_is_not_written():
    source = read_replay(EXAMPLE)
    assert source.header
    writer = ReplayWriter(Kept(), source.header.model_copy(update={"audience": SPECTATOR}))
    with pytest.raises(ReplayError, match="still holds a hidden value"):
        writer.write(source.steps[0])


@pytest.mark.parametrize("fields", [{"kind": "player"}, {"kind": "spectator", "seat": 0}])
def test_only_a_player_has_a_seat(fields):
    with pytest.raises(ValueError, match="has a seat"):
        Audience(**fields)
