"""Compare the optional Rust supervisor with Python on the match machine.

From the checkout, run `uv sync --all-packages` and install the matching wheel with
`uv pip install ./packages/native` (or install the built wheel at its path).
Run `uv run python tests/engine/compare_supervisors.py`; add `--long` for twice the rounds.
PASS means the facts agree and Rust meets the timing checks in the launchers tested.
The Rust p99 may be up to 0.1 ms above Python's.
"""

import argparse
import os
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from itertools import zip_longest
from math import ceil
from pathlib import Path
from statistics import median

from ergodiac.engine.supervisor import (
    Bot,
    BotProgram,
    Fact,
    Fence,
    Launcher,
    PlainLauncher,
    Supervisor,
    make_supervisor,
)

MS = 1_000_000
P99_MARGIN_NS = 100_000
TIMEOUT_LIMIT_MS = 5
ROUNDS = 8
REPLIES_PER_ROUND = 160
TIMEOUTS_PER_ROUND = 24
TIMEOUT_WAIT_MS = 80
FACT_WAIT_MS = 2_000
IMPLEMENTATIONS = ("python", "rust")
HERE = Path(__file__).resolve().parent
ECHO = b"hello\n"

type FactValues = tuple[str, bytes, str, bool]
type Observed = tuple[int, Fact, int]
type Samples = tuple[list[int], list[int], list[int]]


class ComparisonError(Exception):
    """The comparison could not collect a result."""


def say(message: str) -> None:
    print(message, flush=True)  # noqa: T201  # reason: this is a standalone command-line report


def odd(*args: str) -> BotProgram:
    return BotProgram(("python", "odd_bot.py", *args), HERE)


def selected(implementation: str, launcher: Launcher, *programs: BotProgram) -> Supervisor:
    os.environ["ERGODIAC_SUPERVISOR"] = implementation
    supervisor = make_supervisor(programs, launcher)
    actual = supervisor.report["implementation"]
    if actual != implementation:
        raise ComparisonError(f"Asked for {implementation}, got {actual!r}.")
    return supervisor


@contextmanager
def running(supervisor: Supervisor) -> Iterator[Sequence[Bot]]:
    try:
        yield supervisor.start()
    finally:
        supervisor.stop(0)


def collect(supervisor: Supervisor, bots: Sequence[Bot], deadline: int) -> Iterator[Observed]:
    pending = dict(enumerate(bots))
    while pending:
        seen = supervisor.changes()
        for seat, bot in tuple(pending.items()):
            if (found := bot.poll(deadline)) is not None:
                observed = supervisor.now()
                del pending[seat]
                yield seat, found, observed
        if pending:
            now = supervisor.now()
            if now >= deadline + FACT_WAIT_MS * MS:
                raise ComparisonError(f"No fact for seats {list(pending)} after their deadline.")
            # A bot can have ended in time while the reason for its exit is still being found.
            supervisor.wait(seen, deadline if now < deadline else now + MS)


def next_fact(supervisor: Supervisor, bot: Bot, ms: int = FACT_WAIT_MS) -> Fact:
    return next(collect(supervisor, [bot], supervisor.now() + ms * MS))[1]


def facts(implementation: str, launcher: Launcher) -> dict[str, list[FactValues] | list[bool]]:
    results: dict[str, list[FactValues] | list[bool]] = {}

    def record(name: str, *found: Fact) -> None:
        results[name] = [(item.kind, item.line, item.detail, item.by_bot) for item in found]

    supervisor = selected(implementation, launcher, odd("echo"), odd("delay", "0.2"))
    with running(supervisor) as (echo, late):
        echo.send(b"one\ntwo\n", asks=True)
        record("echo", next_fact(supervisor, echo), next_fact(supervisor, echo))
        echo.pause()
        echo.send(b"three\n", asks=True)
        paused = next_fact(supervisor, echo, 80)
        echo.resume()
        record("pause and resume", paused, next_fact(supervisor, echo))

        late.send(b"late\n", asks=True)
        missed = next_fact(supervisor, late, 20)
        arrived = next_fact(supervisor, late)
        late.send(b"again\n", asks=True)
        record("late reply and going on", missed, arrived, next_fact(supervisor, late))

    scenarios = (
        ("too_long", odd("lines", "65536", "3"), 2),
        ("half a line", BotProgram(("python", "-c", "print('half', end='')"), HERE), 1),
        ("exit with a code", odd("exit", "3"), 3),
        ("closing output", odd("closes"), 1),
        ("missing command", BotProgram(("./missing-compare-supervisors-bot",), HERE), 1),
        ("flood", odd("flood"), 102),
    )
    for name, program, count in scenarios:
        supervisor = selected(implementation, launcher, program)
        with running(supervisor) as (bot,):
            record(name, *(next_fact(supervisor, bot) for _ in range(count)))

    supervisor = selected(implementation, launcher, odd("deaf"))
    with running(supervisor) as (bot,):
        ready = next_fact(supervisor, bot)
        bot.send(b"x" * (9 << 20) + b"\n", asks=True)
        record("unread input", ready, next_fact(supervisor, bot, 80))

    supervisor = selected(implementation, launcher, odd("echo"), odd("deaf"))
    try:
        echo, deaf = supervisor.start()
        echo.send(ECHO, asks=True)
        record("before stop", next_fact(supervisor, echo), next_fact(supervisor, deaf))
        echo.pause()
        # With zero grace, the EOF-driven exit of the echo bot races the forced stop.
        results["stop with grace"] = list(supervisor.stop(1_000))
    except BaseException:
        supervisor.stop(0)
        raise
    return results


def compare_facts(launcher: Launcher) -> list[str]:
    python = facts("python", launcher)
    rust = facts("rust", launcher)
    differences = 0
    for name in python:
        for number, (left, right) in enumerate(zip_longest(python[name], rust[name]), 1):
            if left != right:
                differences += 1
                say(f"{name} #{number}  Python {left!r}  Rust {right!r}")
    say(f"Facts (kind, line, detail, by_bot) and stop results: {differences} differences.")
    return [f"{differences} fact or stop differences"] if differences else []


def timed_round(implementation: str, launcher: Launcher, count: int, timeout_ms: int) -> Samples:
    supervisor = selected(implementation, launcher, *(odd("proper") for _ in range(count)))
    stamps: list[int] = []
    notices: list[int] = []
    timeouts: list[int] = []
    # The same bot answers hello and silently consumes events, so it can exercise both deadlines.
    hello = b'{"type":"hello"}\n'
    ready = b'{"type": "ready", "name": "proper"}'
    with running(supervisor) as bots:
        for bot in bots:
            bot.send(hello, asks=True)
        warm_deadline = supervisor.now() + FACT_WAIT_MS * MS
        for seat, found, _ in collect(supervisor, bots, warm_deadline):
            if (found.kind, found.line) != ("reply", ready):
                raise ComparisonError(
                    f"{launcher.name} {implementation} seat {seat} warm-up: {found!r}"
                )
            bots[seat].pause()

        for turn in range(REPLIES_PER_ROUND + TIMEOUTS_PER_ROUND):
            timeout = turn % 7 == 0 and turn // 7 < TIMEOUTS_PER_ROUND
            message = b'{"type":"events"}\n' if timeout else hello
            for bot in bots:
                bot.resume()
            start = supervisor.now()
            deadline = start + (timeout_ms if timeout else FACT_WAIT_MS) * MS
            for bot in bots:
                bot.send(message, asks=True)
            for seat, found, noticed in collect(supervisor, bots, deadline):
                bot = bots[seat]
                bot.pause()
                if timeout and found.kind == "timeout" and noticed >= deadline:
                    timeouts.append(noticed - deadline)
                elif (
                    not timeout
                    and (found.kind, found.line) == ("reply", ready)
                    and start <= found.at <= noticed
                    and bot.judge_unread(found.at) is None
                ):
                    stamps.append(found.at - start)
                    notices.append(noticed - start)
                else:
                    raise ComparisonError(
                        f"{launcher.name} {implementation} seat {seat}: {found!r}"
                    )
    return stamps, notices, timeouts


def measure(launchers: dict[str, dict[str, Launcher]], rounds: int, failures: list[str]) -> None:
    timeout_ms = TIMEOUT_WAIT_MS // len(launchers)
    say(
        f"Times in ms. P99 is the median of each round's nearest-rank p99. "
        f"Timeout deadline {timeout_ms} ms after sending starts."
    )
    say(
        f"{'Launcher':8} {'Bots':>4} {'Impl':6} {'Replies':>8} {'Stamp med/p99':>17}"
        f" {'Loop med/p99':>17} {'Timeouts':>8} {'Late med/max':>17}"
    )
    for name, pair in launchers.items():
        for count in (1, 4):
            samples: dict[str, list[Samples]] = {key: [] for key in IMPLEMENTATIONS}
            for number in range(rounds):
                order = IMPLEMENTATIONS if number % 2 == 0 else IMPLEMENTATIONS[::-1]
                for key in order:
                    samples[key].append(timed_round(key, pair[key], count, timeout_ms))

            tails: dict[str, tuple[float, float]] = {}
            for key, turns in samples.items():
                stamps, notices, late = zip(*turns, strict=True)

                def latency_ns(series: tuple[list[int], ...]) -> tuple[float, float]:
                    p99 = median(sorted(part)[ceil(0.99 * len(part)) - 1] for part in series)
                    return median(item for part in series for item in part), p99

                stamp_med, stamp_p99 = latency_ns(stamps)
                loop_med, loop_p99 = latency_ns(notices)
                all_late = [value for part in late for value in part]
                worst = max(all_late) / MS
                tails[key] = stamp_p99, loop_p99
                say(
                    f"{name:8} {count:4} {key:6} {sum(map(len, stamps)):8}"
                    f" {stamp_med / MS:8.3f}/{stamp_p99 / MS:<8.3f}"
                    f" {loop_med / MS:8.3f}/{loop_p99 / MS:<8.3f}"
                    f" {len(all_late):8} {median(all_late) / MS:8.3f}/{worst:<8.3f}"
                )
                if key == "rust" and worst > TIMEOUT_LIMIT_MS:
                    failures.append(f"{name}/{count} Rust timeout {worst:.3f} ms late")
            for label, python, rust in zip(
                ("stamp", "loop"), tails["python"], tails["rust"], strict=True
            ):
                if rust > python + P99_MARGIN_NS:
                    failures.append(
                        f"{name}/{count} {label} p99 Rust {rust / MS:.3f} ms exceeds Python "
                        f"{python / MS:.3f} ms by more than {P99_MARGIN_NS / MS:g} ms"
                    )


def fences() -> dict[str, Launcher]:
    pair: dict[str, Launcher] = {}
    for implementation in IMPLEMENTATIONS:
        os.environ["ERGODIAC_SUPERVISOR"] = implementation
        try:
            fence = Fence()
            problems = sorted(set(fence.problems.values()))
        except OSError as error:
            problems = [str(error)]
        else:
            if not problems:
                pair[implementation] = fence
                continue
        say(f"Fence unavailable with {implementation}: {'; '.join(problems)}")
    return pair if len(pair) == len(IMPLEMENTATIONS) else {}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--long", action="store_true", help="take twice as many rounds")
    args = parser.parse_args()
    try:
        plain = PlainLauncher()
        with running(selected("rust", plain)):
            pass
        failures = compare_facts(plain)
        launchers: dict[str, dict[str, Launcher]] = {"plain": dict.fromkeys(IMPLEMENTATIONS, plain)}
        if pair := fences():
            launchers["fence"] = pair
        measure(launchers, ROUNDS * (2 if args.long else 1), failures)
    except KeyboardInterrupt:
        say("FAIL: interrupted before the comparison finished.")
        return 2
    except (ComparisonError, OSError, ValueError, RuntimeError) as error:
        say(f"FAIL: comparison could not run. {error}")
        return 2
    tested = " and ".join(launchers)
    say(f"FAIL ({tested}): {'; '.join(failures)}" if failures else f"PASS ({tested})")
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
