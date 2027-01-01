"""Reading and writing replay files. The format is in `specs/replay/README.md`."""

import gzip
import hashlib
import json
import shutil
import zlib
from pathlib import Path
from types import TracebackType
from typing import BinaryIO, Final, Self, cast, final

from pydantic import JsonValue, TypeAdapter, ValidationError
from pydantic_core import from_json

from ergodiac.core.hidden import check, reveal
from ergodiac.core.models import OutputModel, check_json
from ergodiac.core.replay import (
    Footer,
    Header,
    Record,
    Replay,
    ReplayError,
    Result,
    Seeds,
    Step,
)

__all__ = [
    "MAX_FILE",
    "MAX_LINE",
    "MAX_STEPS",
    "MAX_STEP_VALUES",
    "MAX_TOTAL_VALUES",
    "MAX_VALUES",
    "ReplayWriter",
    "compress",
    "read_replay",
    "write_replay",
]

MAX_LINE: Final = 1 << 22
"""The longest line allowed unless the caller says otherwise, in bytes, with its line ending."""

MAX_FILE: Final = 1 << 27
"""The largest replay read unless the caller says otherwise, in bytes, after decompression."""

MAX_STEPS: Final = MAX_FILE - MAX_LINE - 1024
"""The size at which a writer refuses steps, which leaves room for the result, seeds and footer."""

MAX_VALUES: Final = 200_000
"""The most `,`, `[` and `{` bytes in a line, which limits the memory that its values need."""

MAX_TOTAL_VALUES: Final = 10_000_000
"""The same for a whole file, so that many lines cannot add up to too much memory."""

MAX_STEP_VALUES: Final = MAX_TOTAL_VALUES - 2 * MAX_VALUES
"""The number at which a writer refuses steps, which leaves room for the ending."""

# How far the compressed bytes read may be ahead of the lines that came out, besides one line.
_AHEAD = 1 << 20
_FORMAT: dict[str, str | int] = {
    "format": "ergodiac-replay",
    "format_version": 1,
    "frame_encoding": "full",
}
_GZIP = b"\x1f\x8b"
_RECORDS: TypeAdapter[Record] = TypeAdapter(Record)
_NEXT: dict[type[OutputModel] | None, tuple[type[OutputModel], ...]] = {
    None: (Header,),
    Header: (Step, Result),
    Step: (Step, Result),
    Result: (Seeds, Footer),
    Seeds: (Footer,),
    Footer: (),
}


@final
class _Order:
    """Checks that records come in the right order."""

    def __init__(self) -> None:
        self.last: type[OutputModel] | None = None
        self.steps = 0

    def check(self, record: Record) -> None:
        if not isinstance(record, _NEXT[self.last]):
            after = "at the start" if self.last is None else f"after a {self.last.__name__.lower()}"
            message = f"a {record.type} record cannot come {after}"
            raise ReplayError(message)
        if isinstance(record, Step) and record.step != self.steps:
            message = f"step {self.steps} is missing"
            raise ReplayError(message)

    def accept(self, record: Record) -> None:
        self.last = type(record)
        self.steps += isinstance(record, Step)


def _check_size(line: bytes, max_line: int) -> int:
    """Refuse a line that would need too much time or memory to parse.

    Returns:
        The number of values in the line, counted by the bytes that come before them.
    """
    if len(line) > max_line:
        message = f"a line is over {max_line} bytes"
        raise ReplayError(message)
    # A short line can hold very many small values, and each needs far more memory than its text.
    values = sum(line.count(mark) for mark in (b",", b"[", b"{"))
    if values > MAX_VALUES:
        message = f"a line has more than {MAX_VALUES} values"
        raise ReplayError(message)
    return values


def _load(line: bytes) -> JsonValue:
    try:
        return cast("JsonValue", from_json(line))
    except ValueError:
        message = "not JSON"
        raise ReplayError(message) from None


def _parse(line: bytes, data: JsonValue) -> Record | None:
    """Read one line.

    Args:
        line: The line.
        data: The same line as plain data.

    Returns:
        The record, or None if its type is unknown.

    Raises:
        ReplayError: If it is not a record. The message does not quote the data.
    """
    try:
        _ = check_json(data)
        # This also ignores unknown fields inside models that are strict elsewhere.
        return _RECORDS.validate_json(line, extra="ignore")
    except ValidationError as error:
        first = error.errors(include_url=False, include_context=False, include_input=False)[0]
        if first["type"] == "union_tag_invalid" and not first["loc"]:
            return None
        place = ".".join(str(part) for part in first["loc"][:2])
        message = f"not a valid record: {first['type']} {place}".rstrip()
        raise ReplayError(message) from None
    except ValueError as error:
        message = f"not a valid record: {error}"
        raise ReplayError(message) from None


def _check_format(data: JsonValue) -> None:
    """Refuse a header from another version, whatever its other fields look like."""
    if not isinstance(data, dict):
        return  # Not a header at all, which is reported as damage.
    for name, known in _FORMAT.items():
        found = data.get(name, known)
        if type(found) is not type(known) or found != known:
            message = f"this version of Ergodiac cannot read this {name}"
            raise ReplayError(message)


def _check_step(step: Step, header: Header) -> None:
    players = len(header.players)
    seats = [record.seat for record in (*step.actions, *step.requests)]
    seats += [seat for event in step.events for seat in event.visible_to or ()]
    if any(seat >= players for seat in seats):
        message = f"step {step.step} names a seat that is not in the match"
        raise ReplayError(message)
    organiser = header.audience.kind == "organiser"
    for value in (step.state, *(event.payload for event in step.events)):
        if organiser:
            check(value, players)
        elif reveal(value) != value:
            message = "a published copy still holds a hidden value"
            raise ReplayError(message)
    seen = any(request.observation is not None for request in step.requests)
    if not organiser and (step.draws or step.debug is not None or seen):
        message = "a published copy holds draws, debug messages or observations"
        raise ReplayError(message)


def _check_values(record: Record, header: Header) -> None:
    """Check what a record's own model cannot, because it depends on the header.

    Raises:
        ReplayError: If the record names a seat that is not in the match, or holds what its
            audience may not see.
        ValueError: If the state or a payload is not JSON with well-formed markers.
    """
    if isinstance(record, Step):
        _check_step(record, header)
    elif isinstance(record, Result):
        players = len(header.players)
        if record.outcome is not None and len(record.outcome.scores) != players:
            message = f"the outcome needs one score for each of the {players} players"
            raise ReplayError(message)
        if any(fault.seat is not None and fault.seat >= players for fault in record.faults):
            message = "a fault names a seat that is not in the match"
            raise ReplayError(message)
        if any(action.seat >= players for action in record.last_actions or ()):
            message = "last_actions names a seat that is not in the match"
            raise ReplayError(message)
        if record.last_actions is not None and header.audience.kind != "organiser":
            message = "a published copy holds last_actions"
            raise ReplayError(message)
    elif isinstance(record, Seeds) and not (header.audience.kind == "organiser" or header.revealed):
        message = "a copy that is not revealed holds seeds"
        raise ReplayError(message)


@final
class ReplayWriter:
    """Writes a replay while the match runs.

    Each record is flushed at once, so a file that is cut off can still be read. Leaving the `with`
    block closes the file. Without a call to `finish`, the replay is incomplete.

    Example:
        ```python
        with ReplayWriter(path.open("xb"), header) as writer:
            writer.write(step)
            writer.finish(result, Seeds(master_seed=seed.hex))
        ```
    """

    def __init__(
        self,
        file: BinaryIO,
        header: Header,
        *,
        max_bytes: int = MAX_STEPS,
        max_line: int = MAX_LINE,
    ) -> None:
        """Start a replay and write its header.

        Args:
            file: An empty binary file.
            header: The header.
            max_bytes: The size at which steps are refused. `finish` still works after that, so
                that the match can be ended properly. With the default limits, `read_replay` can
                always read the file with its own.
            max_line: The longest line allowed, in bytes.

        Raises:
            ReplayError: If the header cannot be written.
        """
        self._file = file
        self._header = header
        self._max_bytes = max_bytes
        self._max_line = max_line
        self._order = _Order()
        self._digest = hashlib.sha256()
        self._records = 0
        self._bytes = 0
        self._values = 0
        self._failed = False
        self._append(header, max_bytes)

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._file.close()

    @property
    def bytes_left(self) -> int:
        """How many bytes the steps may still use."""
        return self._max_bytes - self._bytes

    @property
    def values_left(self) -> int:
        """How many `,`, `[` and `{` bytes the steps may still use."""
        return MAX_STEP_VALUES - self._values

    def write(self, step: Step) -> None:
        """Add a step.

        Args:
            step: The step. The first is step 0, after the deal.

        Raises:
            ReplayError: If the step is out of order, too large or names an unknown seat.
            ValueError: If the state or a payload is not JSON with well-formed markers.
        """
        self._append(step, self._max_bytes)

    def finish(self, result: Result, seeds: Seeds | None = None) -> None:
        """Add the result, the seeds if given, and the footer.

        Args:
            result: How the match ended.
            seeds: The seeds. This is the only way to write them, so they always follow the result.

        Raises:
            ReplayError: If the replay is already finished, the result does not fit the players in
                the header, or the seeds are not for this audience.
        """
        if seeds is not None:
            _check_values(seeds, self._header)  # Before the result, so that nothing is half done.
        self._append(result)
        if seeds is not None:
            self._append(seeds)
        self._append(Footer(records=self._records, sha256=self._digest.hexdigest()))

    def _append(self, record: Record, max_bytes: int | None = None) -> None:
        if self._failed:
            message = "an earlier write failed, so the end of the file is unknown"
            raise ReplayError(message)
        self._order.check(record)
        _check_values(record, self._header)
        data = record.model_dump(mode="json")
        text = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        line = text.encode() + b"\n"
        values = _check_size(line, self._max_line)
        if max_bytes is not None and len(line) > self.bytes_left:
            message = f"the replay would be larger than its limit of {max_bytes} bytes"
            raise ReplayError(message)
        # Like the bytes, the values keep room for the ending.
        if max_bytes is not None and values > self.values_left:
            message = f"the replay would have more values than its limit of {MAX_TOTAL_VALUES}"
            raise ReplayError(message)
        _ = _parse(line, _load(line))  # Never write what cannot be read, such as very deep nesting.

        self._failed = True
        _ = self._file.write(line)
        self._file.flush()
        self._failed = False
        self._order.accept(record)
        self._digest.update(line)
        self._records += 1
        self._bytes += len(line)
        self._values += values


def write_replay(replay: Replay, file: BinaryIO) -> None:
    """Write a whole replay, such as a published copy, and close the file.

    Args:
        replay: The replay. Without a result, the file has no footer and is incomplete.
        file: An empty binary file.

    Raises:
        ReplayError: If the replay has no header or cannot be written.
    """
    if replay.header is None:
        message = "a replay needs a header"
        raise ReplayError(message)
    with ReplayWriter(file, replay.header) as writer:
        for step in replay.steps:
            writer.write(step)
        if replay.result is not None:
            writer.finish(replay.result, replay.seeds)


@final
class _Packed:
    """A compressed file that stops when much is read but little comes out.

    A gzip file may have many parts, and empty ones take time without adding to the size.
    """

    def __init__(self, file: BinaryIO) -> None:
        self._file = file
        self._taken = 0
        self.allowed = 0

    def read(self, size: int = -1, /) -> bytes:
        data = self._file.read(size)
        self._taken += len(data)
        if self._taken > self.allowed:
            message = "the compressed file is much larger than what is in it"
            raise ReplayError(message)
        return data

    def seek(self, offset: int, /) -> int:
        return self._file.seek(offset)


@final
class _Lines:
    """The records of a file, one line at a time."""

    def __init__(self) -> None:
        self.records: list[Record] = []
        self.size = 0
        self.record_bytes = 0
        self.record_values = 0
        self._order = _Order()
        self._digest = hashlib.sha256()
        self._number = 0
        self._header: Header | None = None

    @property
    def finished(self) -> bool:
        return self._order.last is Footer

    def add(self, line: bytes, values: int) -> str | None:
        """Read the next line.

        Args:
            line: The line, with its ending.
            values: How many values the line counts towards the file limit.

        Returns:
            The problem, if the line is damaged.

        Raises:
            ReplayError: If this version cannot read the format.
        """
        place = f"line {self._number + 1}"
        try:
            data = _load(line)
        except ReplayError as error:
            return f"{place}: {error}"
        if self._number == 0:
            _check_format(data)
        try:
            record = _parse(line, data)
            self._accept(record)
        except ValueError as error:
            return f"{place}: {error}"
        if isinstance(record, Header | Step):
            self.record_bytes += len(line)
            self.record_values += values
        self._digest.update(line)
        self._number += 1
        return None

    def _accept(self, record: Record | None) -> None:
        if record is None:
            if self._number == 0:
                message = "the first record is not a header"
                raise ReplayError(message)
            return
        self._order.check(record)
        if isinstance(record, Header):
            self._header = record
        if self._header is not None:
            _check_values(record, self._header)
        if isinstance(record, Footer) and record != Footer(
            records=self._number, sha256=self._digest.hexdigest()
        ):
            message = "the footer does not match the file"
            raise ReplayError(message)
        self._order.accept(record)
        self.records.append(record)


def _read(
    file: BinaryIO, max_bytes: int, max_line: int, packed: _Packed | None = None
) -> tuple[_Lines, str | None, bool]:
    """Read records up to the end or the first problem.

    Args:
        file: The file, after decompression.
        max_bytes: The largest size to read.
        max_line: The longest line to read.
        packed: The compressed file behind it, if there is one.

    Returns:
        The records, the problem if there is one, and whether the file ends in the middle.

    Raises:
        ReplayError: If the file is too large or this version cannot read it.
    """
    lines = _Lines()
    values = 0
    problem = None
    while problem is None:
        if packed is not None:
            packed.allowed = lines.size + max_line + _AHEAD
        try:
            line = file.readline(max_line + 1)
        except EOFError:  # A compressed file that was cut off.
            if not lines.finished:
                return lines, None, True
            problem = "the compressed data is damaged after the footer"
            break
        except (gzip.BadGzipFile, zlib.error):
            problem = "the compressed data is damaged"
            break
        lines.size += len(line)
        line_values = _check_size(line, max_line)
        values += line_values
        if lines.size > max_bytes:
            message = f"the replay is over {max_bytes} bytes"
            raise ReplayError(message)
        if values > MAX_TOTAL_VALUES:
            message = f"the replay has more than {MAX_TOTAL_VALUES} values"
            raise ReplayError(message)
        if lines.finished and line:
            problem = "there is data after the footer"
        elif not line.endswith(b"\n"):
            return lines, None, not lines.finished
        else:
            problem = lines.add(line, line_values)
    return lines, problem, False


def read_replay(
    source: str | Path | BinaryIO, *, max_bytes: int = MAX_FILE, max_line: int = MAX_LINE
) -> Replay:
    """Read a replay, which may be live, cut off, damaged or hostile.

    Args:
        source: A path, or a binary file that can seek. Compression with gzip is recognised by the
            first bytes, not by the name.
        max_bytes: The largest size to read, after decompression.
        max_line: The longest line to read, in bytes.

    Returns:
        The records that could be read, and a verdict.

    Raises:
        ReplayError: If the file is too large, has a line that is too long, has more values than
            `MAX_VALUES` in a line or `MAX_TOTAL_VALUES` in all, or has a format, format version or
            frame encoding that this version does not know.
    """
    if isinstance(source, str | Path):
        with Path(source).open("rb") as file:
            return read_replay(file, max_bytes=max_bytes, max_line=max_line)
    start = source.tell()
    compressed = source.read(len(_GZIP)) == _GZIP
    _ = source.seek(start)
    if compressed:
        packed = _Packed(source)
        packed.allowed = _AHEAD
        with gzip.GzipFile(fileobj=packed, mode="rb") as unpacked:
            plain = cast("BinaryIO", cast("object", unpacked))
            lines, problem, cut = _read(plain, max_bytes, max_line, packed)
    else:
        lines, problem, cut = _read(source, max_bytes, max_line)

    records = lines.records

    def only[T: Record](kind: type[T]) -> T | None:
        return next((record for record in records if isinstance(record, kind)), None)

    footer = only(Footer)
    replay = Replay(
        header=only(Header),
        steps=tuple(record for record in records if isinstance(record, Step)),
        result=only(Result),
        seeds=only(Seeds),
        verdict="damaged" if problem else "incomplete" if cut else "complete",
        problem=problem,
        sha256=footer.sha256 if footer and not problem and not cut else None,
    )
    object.__setattr__(replay, "_record_size", (lines.record_bytes, lines.record_values))
    return replay


def compress(source: Path, target: Path) -> None:
    """Compress a finished replay with gzip.

    The time and the file's name are left out, so the same file gives the same result with the same
    version of zlib.

    Args:
        source: The finished replay.
        target: The compressed file to create, which must not exist.
    """
    with (
        source.open("rb") as plain,
        target.open("xb") as file,
        gzip.GzipFile(filename="", mode="wb", fileobj=file, mtime=0) as packed,
    ):
        shutil.copyfileobj(plain, packed)
