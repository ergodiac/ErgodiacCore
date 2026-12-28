"""Who plays, who meets whom, and who is paused: sections 6 and 7 of `specs/ladder/README.md`."""

from collections import Counter
from collections.abc import Mapping, Sequence

from ergodiac.core.rng import Rng
from ergodiac.core.seeds import MasterSeed
from ergodiac.engine.ladder.results import Entry, LadderRules

__all__ = ["block_seats", "plan_round", "should_pause"]


def _tables(authors: Counter[str], players: int) -> int:
    """Return the most tables that can be filled when no two entries of an author meet."""
    tables = authors.total() // players
    while sum(min(count, tables) for count in authors.values()) < tables * players:
        tables -= 1
    return tables


def plan_round(
    entries: Sequence[Entry], played: Mapping[str, int], players: int, seed: MasterSeed, number: int
) -> tuple[tuple[str, ...], ...]:
    """Decide who meets whom in one round.

    Args:
        entries: All entries.
        played: The number of results of each entry so far. Those that are missing have none.
        players: The number of players at a table.
        seed: The ladder's own seed. It is not that of any game.
        number: The number of the round, from 1.

    Returns:
        For each table, the names of the entries in the order of the first game's seats. It is
        empty if there are too few of them.
    """
    active = sorted(
        (entry for entry in entries if not entry.paused and not entry.gone),
        key=lambda entry: entry.name,
    )
    tables = _tables(Counter(entry.author for entry in active), players)
    if not tables:
        return ()
    stream = Rng(seed.game_seed()).stream(f"round.{number}")
    stream.shuffle(active)
    chosen: set[str] = set()
    authors: Counter[str] = Counter()
    for entry in sorted(active, key=lambda entry: played.get(entry.name, 0)):
        if authors[entry.author] < tables and len(chosen) < tables * players:
            chosen.add(entry.name)
            authors[entry.author] += 1
    seated = [entry for entry in active if entry.name in chosen]
    first = {entry.author: i for i, entry in reversed([*enumerate(seated)])}
    # Neighbours in this order go to different tables, so entries of one author never meet.
    seated.sort(key=lambda entry: (-authors[entry.author], first[entry.author]))
    planned = [[entry.name for entry in seated[table::tables]] for table in range(tables)]
    for table in planned:
        stream.shuffle(table)
    return tuple(tuple(table) for table in planned)


def block_seats(table: Sequence[str], game: int) -> tuple[str, ...]:
    """Return who has which seat in one game of a block. Everybody moves on by one each time.

    Args:
        table: The players in the order of the first game's seats.
        game: The number of the game in its block, from 0.

    Returns:
        The players in seat order.
    """
    return tuple(table[(seat - game) % len(table)] for seat in range(len(table)))


def should_pause(failed_starts: Sequence[bool], rules: LadderRules) -> bool:
    """Decide whether a bot fails to start so often that it must sit out.

    Args:
        failed_starts: For each result of the current version since it was last brought back,
            whether the bot did not start. The oldest comes first.
        rules: The settings.

    Returns:
        Whether to pause it.
    """
    in_a_row = failed_starts[-rules.failed_in_a_row :]
    return (len(in_a_row) == rules.failed_in_a_row and all(in_a_row)) or (
        sum(failed_starts[-rules.failed_of :]) >= rules.failed
    )
