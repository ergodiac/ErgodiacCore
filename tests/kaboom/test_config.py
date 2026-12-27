"""Section 13 of the rules: the settings."""

from typing import Any

import pytest
from pydantic import ValidationError

from ergodiac.games.kaboom import KaboomConfig

ONE_DECK = {
    "decks": 1,
    "dealt": 6,
    "hand_size": 24,
    "dealer": 0,
    "turn_cap": 150,
    "turns_before_call": 5,
    "pair_rounds": 10,
    "queue": 8,
    "fault_limit": 12,
    "faults_per_card": 3,
    "hand_history": 10,
    "pile_history": 5,
    "log": 200,
}


def test_the_defaults():
    assert KaboomConfig().model_dump() == ONE_DECK


def test_the_defaults_grow_with_the_decks():
    changed = {"decks": 2, "turn_cap": 225, "turns_before_call": 10}
    changed |= {"queue": 16, "fault_limit": 24, "log": 400}

    assert KaboomConfig(decks=2).model_dump() == ONE_DECK | changed


def test_the_hand_size_grows_with_the_cards_dealt():
    assert KaboomConfig(dealt=5).hand_size == 20
    assert KaboomConfig(decks=4, dealt=60).hand_size == 200


def test_a_setting_that_was_given_stays():
    assert KaboomConfig(decks=2, queue=3, turn_cap=1).queue == 3


def test_settings_survive_being_written_down():
    config = KaboomConfig(decks=2, dealt=4)

    assert KaboomConfig.model_validate_json(config.model_dump_json()) == config


@pytest.mark.parametrize(
    "wrong",
    [
        {"decks": 0},
        {"decks": 5},
        {"decks": "two"},
        {"dealt": 0},
        {"dealt": 6, "hand_size": 5},
        {"hand_size": 201},
        {"dealer": -1},
        {"turn_cap": 0},
        {"turns_before_call": -1},
        {"pair_rounds": 0},
        {"queue": 0},
        {"queue": 1001},
        {"fault_limit": 0},
        {"faults_per_card": 0},
        {"hand_history": -1},
        {"hand_history": 21},
        {"pile_history": -1},
        {"pile_history": 21},
        {"log": 0},
        {"log": 801},
        {"unknown": 1},
    ],
)
def test_settings_that_are_refused(wrong: dict[str, Any]):
    with pytest.raises(ValidationError):
        KaboomConfig(**wrong)


def test_the_limits_themselves_are_allowed():
    KaboomConfig(decks=4, dealt=1, hand_size=1, turn_cap=1, turns_before_call=0, pair_rounds=1)
    KaboomConfig(queue=1000, fault_limit=1, faults_per_card=1, hand_history=0, pile_history=0)
    KaboomConfig(hand_history=20, pile_history=20, log=800)


@pytest.mark.parametrize(
    ("players", "settings", "why"),
    [
        (4, {"dealer": 4}, "the last seat is 3"),
        (6, {"dealt": 9}, "leave no card in the deck"),
        (2, {"dealt": 27, "hand_size": 27}, "leave no card in the deck"),
    ],
)
def test_settings_that_do_not_fit_the_players(players: int, settings: dict[str, Any], why: str):
    assert why in (KaboomConfig(**settings).problem(players) or "")


def test_one_card_left_in_the_deck_is_enough():
    assert KaboomConfig(dealt=53 // 2).problem(2) is None


@pytest.mark.parametrize(
    ("settings", "warned"),
    [
        ({}, 0),
        ({"hand_size": 12}, 0),
        ({"hand_size": 11}, 1),
        ({"hand_size": 27}, 0),
        ({"hand_size": 28}, 1),
        ({"turn_cap": 6}, 0),
        ({"turn_cap": 5}, 1),
    ],
)
def test_the_organiser_is_warned_about_unusual_settings(settings: dict[str, Any], warned: int):
    assert len(KaboomConfig(**settings).warnings()) == warned
