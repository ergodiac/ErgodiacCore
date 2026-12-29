from made import game

from ergodiac.engine.ladder.progress import next_game


def test_a_forfeit_in_a_finished_game_does_not_end_the_block():
    played = game("abc", [3, 1, 2], faults=[(0, "crash")])

    assert played.failed_starts == ()
    assert next_game([played], players=3, repeats=2) == 1
