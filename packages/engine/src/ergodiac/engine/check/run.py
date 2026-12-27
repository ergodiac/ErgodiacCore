"""Runs every check on a game, and writes the report."""

import math
import threading
from collections.abc import Callable, Iterable, Mapping
from itertools import count, cycle, islice
from typing import cast, final

from pydantic import ValidationError

from ergodiac.core.boundary import ConfigError, Describe, Description, GameError, explain, plain
from ergodiac.core.env.game import GameClass, Properties
from ergodiac.core.local import GameSide
from ergodiac.core.models import JsonObject
from ergodiac.engine.check.choose import Chooser
from ergodiac.engine.check.pairs import Rule, pairs
from ergodiac.engine.check.process import Again
from ergodiac.engine.check.report import CODES, Finding, Report
from ergodiac.engine.check.rules import (
    Matches,
    Played,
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
    wrong_answer,
)
from ergodiac.engine.check.search import Result, search, shorter, sweep
from ergodiac.engine.check.table import (
    MOST_STEPS_WITH_PLAYER,
    BrokenError,
    Mixture,
    Player,
    Subject,
    Table,
    ask_player,
    play,
    player_mistake,
)

__all__ = ["check_game"]

# The check `ends` plays whole matches, so a game with long ones gets fewer.
_STEPS_FOR_ENDS = 30_000
# How many matches the player plays alone at the start.
_REHEARSALS = 5
# How many bytes of answers a run keeps if the caller chose the time. In memory it is much more.
_MOST_KEPT = 30_000_000
_A_DAY = 86_400


def _describe(game: GameClass, config: JsonObject) -> tuple[Description, bytes]:
    """Ask the game what it is.

    Raises:
        ConfigError: If the settings are wrong.
        GameError: If the game cannot say.
    """
    try:
        command = Describe(config=config).model_dump_json().encode()
    except ValidationError as error:
        message = f"the settings are not plain data: {explain(error)}"
        raise ConfigError(message) from None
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
    reason = None
    if code in {"legal", "refuse"}:
        if not seen & {"free", "listed"}:
            reason = "nobody was asked to act"
        elif code == "refuse" and "free" not in seen:
            reason = "every rule lists its choices, so refuse() is never asked"
        elif code == "legal" and "listed" not in seen:
            reason = "every rule is free, so the check `refuse` tests the actions"
    elif code in {"secrets", "markers"}:
        if "hidden" not in seen:
            reason = "the state hides nothing, and the players could see every change"
        elif "moved" not in seen:
            reason = "no change to a draw or an action changed a hidden value"
        else:
            reason = "every player could see, or work out, every change"
    return reason


type _Test = Callable[[Matches, Chooser], int]


@final
class _Run:
    """One run of the checker."""

    def __init__(
        self, subject: Subject, matches: int, shorten: int, seed: int, seconds: float | None
    ) -> None:
        self.subject = subject
        self.matches = matches
        self.most_shorter = shorten
        self.seed = seed
        self.seconds = seconds
        self.most_kept = math.inf if seconds is None else _MOST_KEPT
        self.findings: dict[str, Finding] = {}
        self.counted = dict.fromkeys(CODES, 0)
        self.not_tested: dict[str, str] = {}
        self.missed = False

    def check(self, code: str, test: Callable[[Chooser], int], **limits: int) -> None:
        """Search for a failure of one rule, and note the result."""
        name = f"{self.seed} {code}"
        limits = {"shorten": self.most_shorter, **limits}
        self.note(code, self.search(test, name=name, **limits))

    def search(self, test: Callable[[Chooser], int], *, name: str, **limits: int) -> Result:
        """Call `search` with the limits of this run."""
        return search(test, name=name, seconds=self.seconds, **{"matches": self.matches, **limits})

    def shorten(self, code: str, found: Result, test: Callable[[Chooser], int]) -> None:
        """Note what was found for one rule. If it failed, look for a shorter match first."""
        if found.broken is not None and self.most_shorter:
            # A slow game would take too long to shorten.
            most = min(5, self.most_shorter) if code == "speed" else self.most_shorter
            # The first four make the same choices as the survey, so they find the same failure.
            name = f"{self.seed} survey"
            again = self.search(test, name=name, shorten=most)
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
            self.not_tested[code] = result.trouble or "no match got far enough to test it"

    def fail(self, code: str, broken: BrokenError) -> None:
        """Note a failure."""
        self.findings[code] = Finding(code, broken.message, broken.steps)

    def everything(self) -> None:
        """Run every check. One that fails does not stop the others."""
        subject = self.subject
        failed: list[BrokenError] = []
        with Again(subject.game) as again:
            if subject.player is not None:
                self._rehearse(subject.player, failed)
            survey = Survey(subject, Played(self.most_kept))
            result = self.search(survey.play, name=f"{self.seed} survey", shorten=0)
            for code, test in (
                ("answers", answers),
                ("legal", legal),
                ("score", score),
                ("speed", speed),
            ):
                found = Result(survey.broken.get(code), survey.counted[code], result.trouble)
                self.shorten(code, found, lambda chooser, test=test: test(subject, chooser))
            lengths = sorted(survey.played.lengths)
            usual = lengths[len(lengths) // 2] if lengths else 1
            if subject.player is not None:
                # Half of the matches may be short, but players must also forfeit late.
                usual = max(usual, subject.length)
            more = self._with_failures(usual)
            played = _mixed(survey.played.kept, more.kept)
            again.send(subject.config, subject.described, played)
            total = len(survey.played.lengths) + len(more.lengths)
            self._replayed(survey, played, total, result.trouble, failed)
            self.check("forfeits", lambda chooser: forfeits(subject, chooser, usual, failed))
            self._ends(survey.played, failed)
            # The matches so far show whether there is anything to test.
            if "free" in subject.seen:
                self.check("refuse", lambda chooser: refuse(subject, chooser, failed))
                if "accepted" not in subject.seen and "refuse" not in self.findings:
                    self.missed = True
                    self.not_tested["refuse"] = (
                        "an action that refuse() allows, because none was found except the "
                        "default. Give check_game some with examples="
                    )
            else:
                self.note("refuse", Result())
            if failed and "answers" not in self.findings:
                self.fail("answers", min(failed, key=lambda broken: len(broken.steps.replies)))
            if "cut" in subject.seen and "answers" not in self.findings:
                self.not_tested["answers"] = (
                    f"what follows after {subject.most_steps} steps, "
                    "except by `ends` and `forfeits`"
                )
            if "repeatable" not in self.findings:
                self._new_process(again)

    def _rehearse(self, player: Player, failed: list[BrokenError]) -> None:
        """Let the player play some matches alone, to learn how long they are.

        Args:
            player: The player that the caller gave.
            failed: Gets the matches in which the game fails.

        Raises:
            PlayerError: If the player makes a mistake, or answers the same request in two ways. The
                matches would then not be the same again, and the game would get the blame.
        """
        subject = self.subject

        def one(chooser: Chooser) -> int:
            table = subject.table(chooser)
            table.mixture = Mixture(None)
            try:
                _play_on(table, chooser, failed)
            finally:
                subject.length = max(subject.length, len(table.replies))
            for position, replies in zip(table.positions, table.replies, strict=False):
                for request, reply in zip(position.requests, replies, strict=True):
                    if ask_player(player, request) != reply.action:
                        message = (
                            "it gave two different actions for the same request. It must not use "
                            "random numbers of its own, or remember earlier requests"
                        )
                        raise player_mistake(message, request)
            return 1

        _ = sweep(one, name=f"{self.seed} player", times=_REHEARSALS, seconds=self.seconds)

    def _with_failures(self, usual: int) -> Played:
        """Play some matches in which bots fail, for the checks that play a match again."""
        # There are fewer of these than of the others, so they get less room.
        played = Played(self.most_kept / 2)

        def one(chooser: Chooser) -> int:
            played.add(self.subject.played(chooser, min(usual, self.subject.most_steps)))
            return 1

        # A match that fails is reported by the check `forfeits`.
        times = (self.matches + 2) // 3
        _ = sweep(one, name=f"{self.seed} failures", times=times, seconds=self.seconds)
        return played

    def _replayed(
        self,
        survey: Survey,
        played: list[Table],
        total: int,
        trouble: str | None,
        failed: list[BrokenError],
    ) -> None:
        """Run the checks that play the same matches again.

        Args:
            survey: The matches of the survey.
            played: Those that went well, and some in which bots failed.
            total: How many there were before some were dropped. New ones take their place.
            trouble: Why a match of the survey could not be used.
            failed: Gets the matches that fail only after a change to a draw or an action.
        """
        matches = cycle(played)

        def replay(code: str, test: _Test, *, share: int = 1) -> Result:
            """Test the matches that went well, if there are any."""
            used = count()

            def match(chooser: Chooser) -> Table:
                if total == len(played) or next(used) < len(played):
                    return next(matches)
                table = self.subject.table(chooser)
                _play_on(table, chooser, failed)
                return table

            result = sweep(
                lambda chooser: test(lambda: match(chooser), chooser),
                name=f"{self.seed} {code}",
                times=(total + share - 1) // share,
                seconds=self.seconds,
            )
            result.trouble = result.trouble or (None if played else trouble)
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
        both = replay("pairs", lambda match, chooser: pairs(rules, match, chooser, failed, tally))
        found = both.broken
        for rule in rules:

            def test(match: Matches, chooser: Chooser, rule: Rule = rule) -> int:
                return pairs([rule], match, chooser, failed)

            if found is None:
                self.note(rule, Result(None, tally[rule], both.trouble))
            elif found.code == rule:
                finish(rule, Result(found, tally[rule]), test)
            else:
                # The other rule stopped the test of both, so test this one alone.
                finish(rule, replay(rule, test), test)
            if (
                {"free", "hidden"} <= self.subject.seen
                and "swapped" not in self.subject.seen
                and rule not in self.findings
            ):
                self.missed = True
                self.not_tested[rule] = (
                    "secrets in the actions of a free rule, because no other legal action was "
                    "found. Give check_game some with examples="
                )

    def _new_process(self, again: Again) -> None:
        """Note what the matches in new processes showed."""
        advice = (
            "Do not loop over a set where the order matters, and do not use hash(), the time, "
            "files or global variables."
        )
        try:
            steps = again.difference(self.seconds)
        except GameError as error:
            self.findings["repeatable"] = Finding("repeatable", f"{error}. {advice}", None)
            return
        if steps is not None:
            message = f"The same match went differently in a new Python process. {advice}"
            self.findings["repeatable"] = Finding("repeatable", message, steps)
        elif again.missing is not None:
            self.not_tested["repeatable"] = f"the part in a new process, because {again.missing}"
            # A game that only this process can load may depend on something outside it.
            self.missed = self.missed or again.failed

    def _ends(self, played: Played, failed: list[BrokenError]) -> None:
        """Count the matches that ended, and play some more to their end."""
        subject = self.subject
        ended = played.ended
        steps = max(_STEPS_FOR_ENDS, int(_STEPS_FOR_ENDS / 10 * (self.seconds or 0)))
        left = [steps, steps]
        # Hypothesis likes to repeat a choice, and a player who always does the same may play for
        # ever. So it chooses only the seeds here.
        result = self.search(
            lambda chooser: ends(subject, chooser, left, failed),
            name=f"{self.seed} ends",
            matches=max(self.matches - ended, min(self.matches, 10)),
            shorten=0,
            choices=0,
        )
        result.counted += ended
        self.note("ends", result)


def _play_on(table: Table, chooser: Chooser, failed: list[BrokenError]) -> None:
    """Play a match to its end, and note it if the game fails."""
    try:
        for _ in play(table, chooser):
            pass
    except GameError as error:
        failed.append(wrong_answer(table, error))
        raise


def _mixed(many: list[Table], few: list[Table]) -> list[Table]:
    """Put one of the few after every two of the many, as there may not be time for all."""
    mixed: list[Table] = []
    rest = iter(few)
    for number, table in enumerate(many, 1):
        mixed.append(table)
        if number % 2 == 0:
            mixed.extend(islice(rest, 1))
    return [*mixed, *rest]


def _actions(examples: Iterable[Mapping[str, object]]) -> tuple[JsonObject, ...]:
    """Copy the examples as plain data.

    Raises:
        ValueError: If one is not an action.
    """
    actions: list[JsonObject] = []
    for example in examples:
        try:
            action = plain(example, "an example")
        except GameError as error:
            raise ValueError(str(error)) from None
        if not isinstance(action, dict) or not isinstance(action.get("kind"), str):
            message = 'an example must be an action, such as {"kind": "orders", "orders": []}'
            raise ValueError(message)
        actions.append(action)
    return tuple(actions)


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
    examples: Iterable[Mapping[str, object]] = (),
    player: Player | None = None,
    matches: int = 100,
    shorten: int = 150,
    seed: int = 0,
    seconds: float | None = None,
) -> Report:
    """Test a game against the rules in `specs/games/README.md`.

    It plays many random matches in this process, and some again in new processes. The same
    arguments give the same report, except for the times. But each check stops after about ten
    seconds, so a slow game or a busy computer gets fewer matches, as `Report.counted` shows.

    Args:
        game: The game's class. Define it at the top of a module, so that a new process can find it.
        config: The settings. Those that are left out get their defaults.
        examples: Actions for the rules made with `allow_any`, such as
            `{"kind": "orders", "orders": [{"side": "buy"}]}`. The checker cannot guess the names of
            their fields. They need not be legal at every moment.
        player: Makes sensible moves, for a game that random moves end too soon. It gets one request
            at a time, as a bot does, and returns a legal action. The same request must always get
            the same answer. A quarter of the matches are played by the player alone, and a quarter
            at random. In the others the player starts, and from some step on, one move in eight or
            every move is random. The player is only called in this process, so it can be any
            function: the new processes repeat the moves.
        matches: How many matches each check plays, at most.
        shorten: How many more matches a check plays after a failure, to find a shorter one. With 0,
            a broken game is tested much faster, but the steps to repeat a failure may be many.
        seed: Decides the random choices. Another seed gives other matches.
        seconds: How long each check may take, for a long run before an event. The default is about
            ten seconds, and there are about ten checks. Raise `matches` as well, because a check
            stops at whichever limit comes first.

    Returns:
        The report. Print it to read it.

    Raises:
        ConfigError: If the settings are wrong.
        ValueError: If `matches` is less than 1, `shorten` is negative, `seconds` is not more than 0
            or is more than a day, or an example is not an action.
        PlayerError: If the player fails or returns an illegal action. It is a `ValueError`.
    """
    if matches < 1 or shorten < 0:
        message = "matches must be at least 1, and shorten at least 0"
        raise ValueError(message)
    if seconds is not None and not 0 < seconds <= _A_DAY:
        message = f"seconds must be more than 0, and at most {_A_DAY}"
        raise ValueError(message)
    settings = cast("JsonObject", dict(config or {}))
    try:
        about, described = _describe(game, settings)
    except GameError as error:
        return _unusable(game, error)
    subject = Subject(game, settings, about, described, _actions(examples))
    if player is not None:
        subject.player, subject.most_steps = player, MOST_STEPS_WITH_PLAYER
    run = _Run(subject, matches, shorten, seed, seconds)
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
        phases={} if player is None and seconds is None else subject.phases,
    )
