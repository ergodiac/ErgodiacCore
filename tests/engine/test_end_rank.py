from test_match import Turns, good, play

from ergodiac.core.env import Outcome


def test_each_bot_is_told_its_own_rank():
    class Ranked(Turns):
        def outcome(self):
            return Outcome(scores=(0.0, 0.0, 0.0), ranks=(2, 3, 1), reason="done")

    played = play(Ranked, good, good, good)
    assert [played.got(seat, "end")[0]["rank"] for seat in range(3)] == [2, 3, 1]
