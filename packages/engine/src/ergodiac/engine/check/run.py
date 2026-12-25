"""Runs every check on a game, and writes the report."""

import json
import threading
from collections.abc import Callable, Mapping
from itertools import cycle
from typing import cast, final

from pydantic import ValidationError

from ergodiac.core.boundary import ConfigError, Description, GameError, explain
from ergodiac.core.env.game import GameClass, Properties
from ergodiac.core.local import GameSide
from ergodiac.core.models import JsonObject
from ergodiac.engine.check.choose import Chooser
from ergodiac.engine.check.pairs import Rule, pairs
from ergodiac.engine.check.process import Again
from ergodiac.engine.check.report import CODES, Finding, Report
from ergodiac.engine.check.rules import (
    Matches,
    Survey,
    answers,
    ends,
    forfeits,
    legal,
    questions,
    refuse,
    repeatable,
    score,
    separate,
    speed,
)
from ergodiac.engine.check.search import Result, search, shorter, sweep
from ergodiac.engine.check.table import BrokenError, Subject, Table

__all__ = ["check_game"]

# The check `ends` plays whole matches, so a game with long ones gets fewer.
_STEPS_FOR_ENDS = 30_000


def _describe(game: GameClass, config: JsonObject) -> tuple[Description, bytes]:
    """Ask the game what it is.

    Raises:
        ConfigError: If the settings are wrong.
        GameError: If the game cannot say.
    """
    command = json.dumps({"call": "describe", "config": config}).encode()
    try:
        data = GameSide(game).exchange(command)
        return Description.model_validate_json(data), data
    except (ConfigError, GameError):
        raise
    except ValidationError as error:
        message = f"the description is wrong: {explain(error)}"
        raise GameError(message) from error
    except Exception as error:
        message = f"the description failed: {type(error).__name__}: {error}"
        raise GameError(message) from error


def _does_not_apply(code: str, seen: set[str]) -> str | None:
    """Say why a check has nothing to test in this game, if that is normal."""
    if code == "refuse" and "free" not in seen:
        return "every rule lists its choices, so refuse() is never asked"
    if code == "legal" and "listed" not in seen:
        return "every rule is free, so the check `refuse` tests the actions"
    if code in {"secrets", "markers"}:
        if "draws" not in seen:
            return "the game draws no random values, so there is nothing to change"
        if "hidden" not in seen:
            return "the state hides nothing, and the players were told of every changed draw"
        if "moved" not in seen:
            return "the hidden values do not depend on the random draws"
    return None


type _Test = Callable[[Matches, Chooser], int]


@final
class _Run:
    """One run of the checker."""

    def __init__(self, subject: Subject, matches: int, shorten: int, seed: int) -> None:
        self.subject = subject
        self.matches = matches
        self.most_shorter = shorten
        self.seed = seed
        self.findings: dict[str, Finding] = {}
        self.counted = dict.fromkeys(CODES, 0)
        self.not_tested: dict[str, str] = {}
        self.missed = False

    def check(self, code: str, test: Callable[[Chooser], int], **limits: int) -> None:
        """Search for a failure of one rule, and note the result."""
        name = f"{self.seed} {code}"
        limits = {"shorten": self.most_shorter, **limits}
        self.note(code, search(test, name=name, matches=self.matches, **limits))

    def shorten(self, code: str, found: Result, test: Callable[[Chooser], int]) -> None:
        """Note what was found for one rule. If it failed, look for a shorter match first."""
        if found.broken is not None and self.most_shorter:
            # A slow game would take too long to shorten.
            most = min(5, self.most_shorter) if code == "speed" else self.most_shorter
            # The first four make the same choices as the survey, so they find the same failure.
            name = f"{self.seed} survey"
            again = search(test, name=name, matches=self.matches, shorten=most)
            found.broken = shorter(found.broken, again.broken)
        self.note(code, found)

    def note(self, code: str, result: Result) -> None:
        """Note the result of one check."""
        self.counted[code] = result.counted
        if result.broken is not None:
            self.fail(code, result.broken)
        elif not result.counted:
            normal = _does_not_apply(code, self.subject.seen)
            if normal is not None and (code in {"legal", "refuse"} or result.trouble is None):
                self.not_tested[code] = normal
                return
            self.missed = True
            reason = "no match got far enough to test it"
            if code in {"secrets", "markers"}:
                reason = "every player could see every changed draw, though the state hides values"
            self.not_tested[code] = result.trouble or reason

    def fail(self, code: str, broken: BrokenError) -> None:
        """Note a failure."""
        self.findings[code] = Finding(code, broken.message, broken.steps)

    def everything(self) -> None:
        """Run every check. One that fails does not stop the others."""
        subject = self.subject
        with Again(subject.game) as again:
            survey = Survey(subject)
            result = search(
                survey.play, name=f"{self.seed} survey", matches=self.matches, shorten=0
            )
            for code, test in (
                ("answers", answers),
                ("legal", legal),
                ("score", score),
                ("speed", speed),
            ):
                found = Result(survey.broken.get(code), survey.counted[code], result.trouble)
                self.shorten(code, found, lambda chooser, test=test: test(subject, chooser))
            again.send(subject.config, subject.described, survey.played)
            self._replayed(survey, result.trouble)
            lengths = sorted(len(table.replies) for table in survey.played)
            usual = lengths[len(lengths) // 2] if lengths else 1
            self.check("forfeits", lambda chooser: forfeits(subject, chooser, usual))
            self._ends(survey.played)
            # The matches so far show whether there is anything to test.
            if "free" in subject.seen:
                self.check("refuse", lambda chooser: refuse(subject, chooser))
            else:
                self.note("refuse", Result())
            if "repeatable" not in self.findings:
                self._new_process(again)

    def _replayed(self, survey: Survey, trouble: str | None) -> None:
        """Run the checks that play the matches of the survey again."""
        matches = cycle(survey.played)

        def replay(code: str, test: _Test, *, share: int = 1) -> Result:
            """Test the matches that went well, if there are any."""
            times = (len(survey.played) + share - 1) // share
            result = sweep(
                lambda chooser: test(lambda: next(matches), chooser),
                name=f"{self.seed} {code}",
                times=times,
            )
            result.trouble = result.trouble or (None if survey.played else trouble)
            return result

        def finish(code: str, found: Result, test: _Test) -> None:
            subject = self.subject
            self.shorten(
                code, found, lambda chooser: test(lambda: subject.played(chooser), chooser)
            )

        finish("repeatable", replay("repeatable", repeatable), repeatable)
        if "questions" in survey.broken:
            self.fail("questions", survey.broken["questions"])
        else:
            finish("questions", replay("questions", questions), questions)
        # Each group has two or three matches.
        finish("separate", replay("separate", separate, share=2), separate)

        tally: dict[str, int] = {"secrets": 0, "markers": 0}
        rules: tuple[Rule, Rule] = ("secrets", "markers")
        both = replay("pairs", lambda match, chooser: pairs(rules, match, chooser, tally))
        for rule in rules:

            def test(match: Matches, chooser: Chooser, rule: Rule = rule) -> int:
                return pairs([rule], match, chooser)

            if both.broken is None:
                self.note(rule, Result(None, tally[rule], both.trouble))
            else:
                finish(rule, replay(rule, test), test)

    def _new_process(self, again: Again) -> None:
        """Note what the matches in new processes showed."""
        advice = (
            "Do not loop over a set where the order matters, and do not use hash(), the time, "
            "files or global variables."
        )
        try:
            steps = again.difference()
        except GameError as error:
            self.findings["repeatable"] = Finding("repeatable", f"{error}. {advice}", None)
            return
        if steps is not None:
            message = f"The same match went differently in a new Python process. {advice}"
            self.findings["repeatable"] = Finding("repeatable", message, steps)
        elif again.missing is not None:
            self.not_tested["repeatable"] = f"the part in a new process, because {again.missing}"

    def _ends(self, played: list[Table]) -> None:
        """Count the matches that ended, and play some more to their end."""
        subject = self.subject
        ended = sum(table.position.over for table in played)
        left = [_STEPS_FOR_ENDS]
        failed: list[BrokenError] = []
        # Hypothesis likes to repeat a choice, and a player who always does the same may play for
        # ever. So it chooses only the seeds here.
        result = search(
            lambda chooser: ends(subject, chooser, left, failed),
            name=f"{self.seed} ends",
            matches=max(self.matches - ended, min(self.matches, 10)),
            shorten=0,
            choices=0,
        )
        result.counted += ended
        self.note("ends", result)
        if failed and "answers" not in self.findings:
            self.fail("answers", min(failed, key=lambda broken: len(broken.steps.replies)))


def _in_thread(work: Callable[[], None]) -> None:
    """Run the work in a thread of its own.

    Hypothesis keeps its settings for each thread. So a caller that uses Hypothesis as well, such as
    a test, is not disturbed.
    """
    failed: list[BaseException] = []

    def run() -> None:
        try:
            work()
        except BaseException as error:  # noqa: BLE001  # reason: it is raised again in the caller's thread
            failed.append(error)

    thread = threading.Thread(target=run, name="game checker", daemon=True)
    thread.start()
    thread.join()
    if failed:
        raise failed[0]


def _unusable(game: GameClass, error: GameError) -> Report:
    """Report a game that cannot even say what it is."""
    about = cast("object", getattr(game, "properties", None))
    known = isinstance(about, Properties)
    reason = "the game could not say what it is"
    return Report(
        game=about.name if known else game.__name__,
        rules_version=about.rules_version if known else 0,
        passed=False,
        findings=(Finding("answers", f"The game cannot be used: {error}.", None),),
        counted=dict.fromkeys(CODES, 0),
        not_tested={code: reason for code in CODES if code != "answers"},
        slowest_ms=0.0,
        largest_bytes=0,
    )


def check_game(
    game: GameClass,
    config: Mapping[str, object] | None = None,
    *,
    matches: int = 100,
    shorten: int = 150,
    seed: int = 0,
) -> Report:
    """Test a game against the rules in `specs/games/README.md`.

    It plays many random matches in this process, and some again in new processes. The same
    arguments give the same report, except for the times. A slow game gets fewer matches, as
    `Report.counted` shows.

    Args:
        game: The game's class. Define it at the top of a module, so that a new process can find it.
        config: The settings. Those that are left out get their defaults.
        matches: How many matches each check plays, at most.
        shorten: How many more matches a check plays after a failure, to find a shorter one. With 0,
            a broken game is tested much faster, but the steps to repeat a failure may be many.
        seed: Decides the random choices. Another seed gives other matches.

    Returns:
        The report. Print it to read it.

    Raises:
        ConfigError: If the settings are wrong.
        ValueError: If `matches` is less than 1, or `shorten` is negative.
    """
    if matches < 1 or shorten < 0:
        message = "matches must be at least 1, and shorten at least 0"
        raise ValueError(message)
    settings = cast("JsonObject", dict(config or {}))
    try:
        about, described = _describe(game, settings)
    except GameError as error:
        return _unusable(game, error)
    subject = Subject(game, settings, about, described)
    run = _Run(subject, matches, shorten, seed)
    _in_thread(run.everything)
    return Report(
        game=about.name,
        rules_version=about.rules_version,
        passed=not run.findings and not run.missed,
        findings=tuple(run.findings[code] for code in CODES if code in run.findings),
        counted=run.counted,
        not_tested=run.not_tested,
        slowest_ms=subject.slowest_ms,
        largest_bytes=subject.largest_bytes,
    )
