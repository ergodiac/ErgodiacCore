from players import play


def shown(value: object) -> object:
    return value["$hidden"]["value"] if isinstance(value, dict) and "$hidden" in value else value


def test_the_replay_shows_the_real_table_and_who_may_see_it():
    for players in (2, 4):
        for game in play(players, players=players):
            table, state = game.match.table, game.state()
            assert state["pile"] == " ".join(table.pile)
            hands = state["hands"]
            assert isinstance(hands, list)
            for seat, hand in enumerate(hands):
                assert isinstance(hand, dict)
                assert {int(pos): shown(card) for pos, card in hand.items()} == {
                    pos: table.card((seat, pos)) for pos in table.held(seat)
                }
                if not game.is_over():
                    for pos, card in hand.items():
                        assert card["$hidden"]["visible_to"] == table.who_knows((seat, int(pos)))
            private = [[e for to, e in game.match.journal.step if to == s] for s in range(players)]
            events = state["private_events"]
            assert isinstance(events, list)
            assert [shown(event) for event in events] == private
            assert [event["$hidden"]["visible_to"] for event in events] == [
                [seat] for seat in range(players)
            ]
