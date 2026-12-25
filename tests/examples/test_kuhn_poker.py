"""The rules of Kuhn poker, worked out by hand."""

import json
from typing import Any

import pytest
from kuhn_poker import KuhnPoker, KuhnPokerConfig

from ergodiac.core.boundary import Reply
from ergodiac.core.env import Turn
from ergodiac.core.local import connect
from ergodiac.core.rng import Rng
from ergodiac.core.seeds import MasterSeed

SEED = MasterSeed("5e" * 32).game_seed()


def new_host(settings: dict[str, Any]) -> Any:
    """Run the game as a match would. `Any` lets the tests look inside the plain data."""
    return connect(KuhnPoker, settings)


def new_game(hands: int = 20) -> KuhnPoker:
    game = KuhnPoker(KuhnPokerConfig(hands=hands), 2, Rng(SEED))
    game.setup()
    return game


def set_hand(game: KuhnPoker, first_card: str, second_card: str) -> int:
    """Give cards to the players in the order in which they act. Return who acts first."""
    first = game.first
    game.cards = [first_card, second_card] if first == 0 else [second_card, first_card]
    game.unseen = next(card for card in "JQK" if card not in game.cards)
    return first


def play(game: KuhnPoker, *moves: str) -> None:
    for move in moves:
        (seat,) = game.to_act()
        assert move in [rule.kind for rule in game.legal(seat)]
        game.apply(Turn(actions={seat: {"kind": move}}, faults={}, forfeits=frozenset()))


@pytest.mark.parametrize(
    ("cards", "moves", "first_wins"),
    [
        ("KQ", ["check", "check"], 1),
        ("JQ", ["check", "check"], -1),
        ("JK", ["bet", "fold"], 1),  # a bluff
        ("QJ", ["bet", "call"], 2),
        ("QK", ["bet", "call"], -2),
        ("QJ", ["check", "bet", "fold"], -1),  # a bluff by the second player
        ("KJ", ["check", "bet", "call"], 2),
        ("QK", ["check", "bet", "call"], -2),
    ],
)
def test_every_way_that_a_hand_can_go(cards: str, moves: list[str], first_wins: int):
    game = new_game()
    first = set_hand(game, *cards)
    play(game, *moves)
    assert game.hands_played == 1
    assert game.chips[first] == first_wins
    assert game.chips[1 - first] == -first_wins


def test_players_swap_who_goes_first_and_the_match_ends():
    game = new_game(hands=3)
    first = game.first
    play(game, "check", "check")
    assert list(game.to_act()) == [1 - first]
    play(game, "bet", "fold")
    assert list(game.to_act()) == [first]
    play(game, "bet", "fold")
    assert game.is_over()
    assert game.outcome().reason == "all_hands_played"


def test_a_hand_deals_three_different_cards():
    game = new_game()
    for _ in range(10):
        assert sorted([*game.cards, game.unseen]) == ["J", "K", "Q"]
        play(game, "bet", "fold")


def test_a_bot_that_fails_checks_or_folds():
    host = new_host({})
    position = host.start(2, SEED)
    assert position.requests[0].default == {"kind": "check"}
    position = host.step([Reply(seat=position.requests[0].seat, action={"kind": "bet"})])
    assert position.requests[0].default == {"kind": "fold"}


def test_a_forfeit_costs_two_chips_for_each_hand_that_is_left():
    host = new_host({"hands": 5})
    position = host.start(2, SEED)
    first = position.requests[0].seat
    position = host.step([Reply(seat=first, action={"kind": "bet"})])
    position = host.step([Reply(seat=1 - first, action={"kind": "fold"})])
    # The second player goes first now, and leaves with this hand and 3 more to play.
    position = host.step([Reply(seat=1 - first, forfeit=True)])
    assert position.over
    assert position.outcome.scores[first] == 1 + 2 * 4
    assert position.outcome.scores[1 - first] == -1 - 2 * 4
    assert position.outcome.reason == "forfeit"
    assert position.outcome.forfeits == (1 - first,)


def test_a_match_that_stops_part_way_counts_only_finished_hands():
    game = new_game()
    assert game.outcome().scores == (0, 0)
    first = set_hand(game, "K", "Q")
    play(game, "check", "check")
    play(game, "bet")
    assert game.outcome().scores[first] == 1
    assert game.outcome().scores[1 - first] == -1
    assert game.outcome().reason == "unfinished"


def test_a_player_never_learns_the_other_cards_from_a_request():
    game = new_game()
    first = set_hand(game, "Q", "J")
    before = game.observe(first), game.legal(first), game.to_act()
    set_hand(game, "Q", "K")
    assert (game.observe(first), game.legal(first), game.to_act()) == before
    assert game.observe(first)["card"] == "Q"


@pytest.mark.parametrize("show", [False, True])
def test_cards_after_a_fold_are_secret_unless_the_setting_shows_them(show):
    host = new_host({"hands": 1, "show_after_fold": show})
    position = host.start(2, SEED)
    first = position.requests[0].seat
    position = host.step([Reply(seat=first, action={"kind": "bet"})])
    position = host.step([Reply(seat=1 - first, action={"kind": "fold"})])
    assert position.over
    cards = [card["$hidden"]["value"] for card in position.state["cards"]]
    assert [card["$hidden"]["visible_to"] for card in position.state["cards"]] == [[0], [1]]
    assert position.state["unseen"]["$hidden"]["visible_to"] == []
    assert position.events[-1].payload["cards"] == (cards if show else None)
    assert position.state["last_hand"]["cards"] == (cards if show else None)
    if not show:
        public = {k: v for k, v in position.state.items() if k not in ("cards", "unseen")}
        shown = json.dumps([public, position.outcome.detail, position.events[-1].payload])
        assert not any(f'"{card}"' in shown for card in "JQK")


def test_a_showdown_shows_both_cards():
    game = new_game()
    first = set_hand(game, "K", "Q")
    cards = game.cards
    play(game, "bet", "call")
    assert game.last_hand == {"winner": first, "chips": 2, "cards": cards}
