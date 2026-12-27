"""What the checker says about a game."""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import final, override

from ergodiac.core.boundary import Reply

__all__ = ["CODES", "Finding", "Report", "Steps"]

CODES: Mapping[str, str] = MappingProxyType(
    {
        "answers": "matches",
        "repeatable": "matches",
        "questions": "matches",
        "legal": "actions",
        "refuse": "actions",
        "ends": "matches",
        "score": "positions",
        "forfeits": "matches with a forfeit or a fault",
        "separate": "groups of matches that took turns",
        "secrets": "pairs of matches",
        "markers": "pairs of matches",
        "speed": "steps",
    }
)
"""Every check in `specs/games/README.md`, and what its count means."""

_SHOWN_STEPS = 20
_SHOWN_TEXT = 300


def _shorten(text: str) -> str:
    return text if len(text) <= _SHOWN_TEXT else f"{text[:_SHOWN_TEXT]}... ({len(text)} characters)"


def _say(reply: Reply) -> str:
    if reply.forfeit:
        return f"player {reply.seat} forfeits"
    if reply.fault is not None:
        busy = " and was still busy" if reply.busy else ""
        return f"player {reply.seat} has the fault {reply.fault}{busy}"
    return f"player {reply.seat} sends {_shorten(json.dumps(reply.action))}"


@final
@dataclass(frozen=True, slots=True)
class Steps:
    """How to repeat a failure.

    Attributes:
        players: The number of players.
        seed: The game's seed, for `GameSeed`.
        replies: The replies in each step, in order.
        note: What else to do, such as which random draw was changed.
    """

    players: int
    seed: str
    replies: tuple[tuple[Reply, ...], ...] = ()
    note: str = ""

    @override
    def __str__(self) -> str:
        count = "1 player" if self.players == 1 else f"{self.players} players"
        lines = [f'{count}, GameSeed("{self.seed}")']
        for number, replies in enumerate(self.replies[:_SHOWN_STEPS], start=1):
            lines.append(f"step {number}: {'; '.join(map(_say, replies))}")
        if (more := len(self.replies) - _SHOWN_STEPS) > 0:
            lines.append(f"and {more} more steps, which are in `replies`")
        if self.note:
            lines.append(self.note)
        return "\n".join(lines)


@final
@dataclass(frozen=True, slots=True)
class Finding:
    """One rule that the game broke.

    Attributes:
        code: The check that failed, from the table in `specs/games/README.md`.
        message: What is wrong, and how to correct it.
        steps: The shortest match that was found to fail. None if it fails before a match.
    """

    code: str
    message: str
    steps: Steps | None


@final
@dataclass(frozen=True, slots=True)
class Report:
    """The result of testing a game.

    Attributes:
        game: The game's name.
        rules_version: The version of its rules. It is 0 if the game could not say.
        passed: Whether every check that applies to this game was tested, and none failed.
        findings: The rules that the game broke, with at most one finding for each check.
        counted: How often each check was really tested. `CODES` says what is counted.
        not_tested: The checks, or parts of them, that tested nothing, and why.
        slowest_ms: The longest step, in milliseconds. Two reports are equal even if it differs.
        largest_bytes: The size of the largest position.
        phases: How often an action was chosen in each phase that was reached. It is empty unless
            `player` or `seconds` was given.
    """

    game: str
    rules_version: int
    passed: bool
    findings: tuple[Finding, ...]
    counted: Mapping[str, int]
    not_tested: Mapping[str, str]
    slowest_ms: float = field(compare=False)
    largest_bytes: int
    phases: Mapping[str, int] = field(default_factory=dict[str, int])

    @override
    def __str__(self) -> str:
        if self.passed:
            verdict = "passed. Each check that applies was tested, and none found a fault."
        elif self.findings:
            verdict = f"failed {len(self.findings)} of {len(CODES)} checks."
        else:
            verdict = "did not pass, because a check that it needs was not tested."
        lines = [f"{self.game}, rules version {self.rules_version}: {verdict}", ""]
        failed = {finding.code: finding for finding in self.findings}
        for code, unit in CODES.items():
            if code in failed:
                state = "FAILED"
            elif self.counted[code]:
                state = f"tested on {self.counted[code]} {unit}"
                if code in self.not_tested:
                    state += f". Not tested: {self.not_tested[code]}"
            else:
                state = f"not tested: {self.not_tested[code]}"
            lines.append(f"  {code:<11}{state}")
        for finding in self.findings:
            lines += ["", f"{finding.code}: {finding.message}"]
            if finding.steps is not None:
                lines.append("  To repeat it:")
                lines += [f"    {line}" for line in str(finding.steps).splitlines()]
        lines += [
            "",
            f"The slowest step took {self.slowest_ms:.1f} ms.",
            f"The largest position was {self.largest_bytes} bytes.",
        ]
        if self.phases:
            phases = ", ".join(f"{phase} {count}" for phase, count in self.phases.items())
            lines.append(f"Phases reached, with the number of actions chosen: {phases}.")
        lines += [
            "This says what was tested. A game may still have faults that no match here showed.",
        ]
        return "\n".join(lines)
