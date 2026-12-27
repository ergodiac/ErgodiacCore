"""Kaboom: finish with the lowest total in your hand.

Your cards lie face down, and you have seen only one of them. On your turn you draw a card, and
either throw it on the pile or put it in place of one of your cards. After that, everybody may name
face-down cards that they think have the same rank as the card on the pile. A right guess gets rid
of a card, and a wrong one costs a penalty card. A six, seven, jack or queen lets you look at cards
or swap them. If you think that you have the lowest hand, call Kaboom, and everybody else gets one
more turn.

The rules: https://github.com/ergodiac/ErgodiacCore/blob/main/specs/games/kaboom.md
A guide to your first bot: https://github.com/ergodiac/ErgodiacCore/blob/main/docs/kaboom-bot.md
"""

from typing import TYPE_CHECKING, ClassVar, cast, override

from ergodiac.core.boundary import ConfigError
from ergodiac.core.env import (
    Environment,
    LegalAction,
    Outcome,
    Properties,
    Turn,
    allow,
    hidden,
    integer,
    list_of,
    one_of,
    some_of,
)
from ergodiac.games.kaboom.cards import value
from ergodiac.games.kaboom.config import LONGEST_QUEUE, KaboomConfig
from ergodiac.games.kaboom.effects import targets
from ergodiac.games.kaboom.match import Match, Part, ref
from ergodiac.games.kaboom.rules import play
from ergodiac.games.kaboom.table import Place

if TYPE_CHECKING:
    from collections.abc import Callable

__all__ = ["Kaboom"]


class Kaboom(Environment[KaboomConfig]):
    """One match. `specs/games/kaboom.md` has the rules, the requests and the events."""

    properties: ClassVar[Properties] = Properties(
        name="kaboom",
        rules_version=1,
        min_players=2,
        max_players=6,
        higher_score_wins=False,
        handles_faults=True,
        # The rules end a match long before this. It is a safety net.
        max_steps=300_000,
        max_bytes=1 << 20,
    )

    @override
    def setup(self) -> None:
        if problem := self.config.problem(self.players):
            raise ConfigError(problem)
        for warning in self.config.warnings():
            self.debug(warning)
        self.match: Match = Match(self.config, self.players, self.rng)
        self.over: bool = False
        # The rules are one generator. It asks for answers with `yield`, and `apply` sends them.
        self.script: Part = play(self.match)
        self.asked: dict[int, str] = next(self.script)

    @override
    def to_act(self) -> dict[int, str]:
        return self.asked

    @override
    def is_over(self) -> bool:
        return self.over

    @override
    def apply(self, turn: Turn) -> None:
        self.match.journal.step.clear()
        try:
            self.asked = self.script.send(turn)
        except StopIteration:
            self.asked, self.over = {}, True
        for to, event in self.match.journal.step:
            fields = {name: field for name, field in event.items() if name != "kind"}
            self.emit(str(event["kind"]), fields, visible_to=None if to is None else [to])

    @override
    def observe(self, seat: int) -> dict[str, object]:
        match = self.match
        return {
            "me": seat,
            "clock": match.journal.clock,
            **self._open(),
            "faults": self._faults(seat),
            "known": self._known(seat),
            "hand_history": self._hand_history(seat),
            "log": match.journal.seen_by(seat),
            "now": match.now.get(seat, {}),
        }

    @override
    def legal(self, seat: int) -> list[LegalAction]:
        phase = self.asked[seat]
        own, others = targets(self.match, seat)
        held = [pos for _, pos in own]

        def at(places: list[Place]) -> LegalAction:
            return allow("look", at=one_of([ref(place) for place in places]))

        rules: dict[str, Callable[[], list[LegalAction]]] = {
            "first_look": lambda: [allow("look", pos=one_of(held))],
            "turn": lambda: [allow("place"), allow("swap", pos=one_of(held))],
            "pair": self._pair_rule,
            "give": lambda: [self._give_rule(seat, held)],
            "six": lambda: [at(own)],
            "seven": lambda: [at(others)],
            "jack": lambda: [
                allow("skip"),
                allow("swap", pos=one_of(held), at=one_of([ref(place) for place in others])),
            ],
            "queen": lambda: [allow("skip"), at(own + others)],
            "queen_second": lambda: [at(others if self._first_was_own(seat) else own)],
            "queen_swap": lambda: [allow("skip"), allow("swap")],
            "shuffle": lambda: [allow("keep"), allow("shuffle")],
            "call": lambda: [allow("end_turn"), allow("call")],
        }
        return rules[phase]()

    def _pair_rule(self) -> list[LegalAction]:
        config = self.config
        queue = list_of(
            at_most=LONGEST_QUEUE,
            seat=integer(0, self.players - 1),
            pos=integer(0, config.hand_size - 1),
        )
        return [allow("pair", queue=queue)]

    def _give_rule(self, seat: int, held: list[int]) -> LegalAction:
        owed = cast("list[object]", self.match.now[seat]["owed"])
        count = min(len(owed), len(held))
        return allow("give", positions=some_of(held, at_least=count, at_most=count))

    def _first_was_own(self, seat: int) -> bool:
        looked = cast("list[dict[str, object]]", self.match.now[seat]["looked"])
        return looked[0]["seat"] == seat

    @override
    def outcome(self) -> Outcome:
        match = self.match
        live = {seat: sum(map(value, match.table.cards(seat))) for seat in match.live()}
        scores = live | match.out
        ranks = {seat: 1 + sum(s < score for s in live.values()) for seat, score in live.items()}
        last = len(live) + 1
        return Outcome(
            scores=tuple(scores[seat] for seat in range(self.players)),
            ranks=tuple(ranks.get(seat, last) for seat in range(self.players)),
            reason=(match.ending if self.over else None) or "unfinished",
            forfeits=tuple(sorted(match.out)),
        )

    @override
    def state(self) -> dict[str, object]:
        match, table = self.match, self.match.table
        seats = range(self.players)

        def card(place: Place) -> object:
            here = table.card(place)
            return here if self.over else hidden(here, table.who_knows(place))

        journal = match.journal.step
        return {
            **self._open(),
            # Text for all that is long and in no single place. Lists would make the replay of a
            # long match larger than the library allows.
            "pile": " ".join(table.pile),
            "pile_history": [" ".join(pile) for pile in table.old_piles],
            "hands": [{str(pos): card((seat, pos)) for pos in table.held(seat)} for seat in seats],
            # In the order in which they will be drawn.
            "deck_cards": hidden(" ".join(reversed(table.deck)), []),
            "drawn": None if match.drawn is None else hidden(match.drawn[1], [match.drawn[0]]),
            "asked": [[seat, phase] for seat, phase in self.asked.items()],
            "memories": [
                hidden(self._memory(seat) | {"faults": self._faults(seat)}, [seat])
                for seat in seats
            ],
            "events": [event for to, event in journal if to is None],
            # One list for each player, also when it is empty. A list that is sometimes missing
            # would tell the others that somebody was told something.
            "private_events": [
                hidden([event for to, event in journal if to == seat], [seat]) for seat in seats
            ],
        }

    # What the players see, in the form of section 14 of the rules.

    def _open(self) -> dict[str, object]:
        """Return what everybody sees."""
        match, table = self.match, self.match.table
        return {
            "active": match.active,
            "dealer": self.config.dealer,
            "caller": match.caller,
            "turns": sum(match.turns),
            "deck": len(table.deck),
            "players": [
                {"held": table.held(seat), "turns": match.turns[seat], "out": seat in match.out}
                for seat in range(self.players)
            ],
            "pile": table.pile,
            "pile_history": table.old_piles,
        }

    def _known(self, seat: int) -> list[dict[str, object]]:
        return [
            {**ref(place), "card": known.card, "since": known.since, "how": known.how}
            for place, known in sorted(self.match.table.known[seat].items())
        ]

    def _hand_history(self, seat: int) -> list[dict[str, object]]:
        return [
            {"seat": entry.seat, "cards": list(entry.cards), "size": entry.size, "at": entry.at}
            for entry in self.match.table.old_hands[seat]
        ]

    def _memory(self, seat: int) -> dict[str, object]:
        """Return what a player remembers as short text, for the replay.

        An old hand is the time of the shuffle, the number of cards, and the cards that this player
        knew, such as `245/6 3h 7d`.
        """
        known, old = self.match.table.known[seat], self.match.table.old_hands[seat]
        return {
            "known": {
                f"{owner}:{pos}": f"{card.card}, {card.how} at {card.since}"
                for (owner, pos), card in sorted(known.items())
            },
            "hand_history": {
                str(owner): [
                    " ".join((f"{entry.at}/{entry.size}", *entry.cards))
                    for entry in old
                    if entry.seat == owner
                ]
                for owner in range(self.players)
            },
        }

    def _faults(self, seat: int) -> dict[str, object]:
        match = self.match
        return {"in_a_row": match.in_a_row[seat], "pairing": match.pair_faults[seat]}
