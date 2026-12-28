"""Make the results of games by hand."""

from collections.abc import Sequence

from ergodiac.core.outcome import Outcome
from ergodiac.core.replay import Fault, Result
from ergodiac.engine.ladder import Entry, GameResult, Player


def version(number: int) -> str:
    """Return a hash that stands for a version of a bot."""
    return f"{number:064x}"


def entry(name: str, author: str = "", current: int = 1, **more: bool) -> Entry:
    return Entry(name=name, author=author or f"author of {name}", version=version(current), **more)


def game(
    players: str,
    ranks: Sequence[int] | None = None,
    *,
    block: int = 1,
    number: int = 0,
    scores: Sequence[float] | None = None,
    higher: bool = True,
    faults: Sequence[tuple[int | None, str]] = (),
    old: str = "",
) -> GameResult:
    """Make one game. Each player is one letter, and those in `old` play an old version.

    With neither ranks nor scores, the game is void.
    """
    outcome = None
    if ranks is not None or scores is not None:
        outcome = Outcome(
            scores=tuple(scores or [0.0] * len(players)),
            ranks=None if ranks is None else tuple(ranks),
            reason="over",
        )
    return GameResult(
        match_id=f"{block}-{number}",
        round=1,
        block=block,
        game=number,
        players=tuple(
            Player(entry=name, version=version(0 if name in old else 1)) for name in players
        ),
        rules_version=1,
        higher_score_wins=higher,
        result=Result(
            status="void" if outcome is None else "completed",
            outcome=outcome,
            faults=tuple(Fault(seat=seat, code=code) for seat, code in faults),
        ),
    )
