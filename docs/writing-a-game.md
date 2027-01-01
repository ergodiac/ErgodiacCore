# Writing a game

A game is one Python class. You answer eight questions about it, and the library does the rest: it
asks the bots, checks their replies, writes the replay and stops games that go wrong.

Install Ergodiac as in [Your first bot](your-first-bot.md). You do not need to know how bots run or how
messages are sent.

## A whole game

Two players take turns to take one to three stones. Whoever takes the last stone wins. This is
[`examples/take_stones.py`](../examples/take_stones.py).

```python
from pydantic import Field

from ergodiac.core.env import (
    Environment,
    InputModel,
    LegalAction,
    Outcome,
    Properties,
    Turn,
    allow,
    integer,
)


class TakeStonesConfig(InputModel):
    """The settings that an organiser can change."""

    stones: int = Field(default=15, ge=1, le=1000, description="Stones on the table at the start.")
    most: int = Field(default=3, ge=1, le=100, description="The most that a player may take.")


class TakeStones(Environment[TakeStonesConfig]):
    """One match."""

    properties = Properties(name="take_stones", rules_version=1, min_players=2, max_players=2)

    def setup(self) -> None:
        self.stones = self.config.stones
        self.turn = self.rng.stream("first_player").randint(0, 1)
        self.winner: int | None = None
        self.reason = "unfinished"

    def to_act(self) -> dict[int, str]:
        return {self.turn: "take"}

    def observe(self, seat: int) -> dict[str, object]:
        return {"stones": self.stones}

    def legal(self, seat: int) -> list[LegalAction]:
        return [allow("take", count=integer(1, min(self.config.most, self.stones)))]

    def apply(self, turn: Turn) -> None:
        if turn.forfeits:
            self.winner, self.reason = 1 - self.turn, "forfeit"
            return
        count = turn.actions[self.turn]["count"]
        self.stones -= count
        self.emit("taken", {"player": self.turn, "count": count})
        if self.stones == 0:
            self.winner, self.reason = self.turn, "last_stone"
        self.turn = 1 - self.turn

    def is_over(self) -> bool:
        return self.winner is not None

    def outcome(self) -> Outcome:
        if self.winner is None:
            return Outcome(scores=(0.5, 0.5), reason=self.reason)
        return Outcome(scores=(1 - self.winner, self.winner), reason=self.reason)

    def state(self) -> dict[str, object]:
        return {"stones": self.stones, "turn": self.turn}
```

## The eight questions

| Method | Question |
|---|---|
| `setup()` | How does a match start? |
| `to_act()` | Who must act now, and what are they asked for? |
| `observe(seat)` | What does this player see? |
| `legal(seat)` | What may this player do? |
| `apply(turn)` | What happens when they do it? |
| `is_over()` | Has the game ended? |
| `outcome()` | What is each player's score? |
| `state()` | What is the whole state, for viewers and replays? |

A match goes like this. `setup` runs once. Then, until `is_over()` is true, the library asks
`to_act`, `observe` and `legal`, sends the requests to the bots, checks the replies, and calls
`apply`.

**Only `setup` and `apply` change the match.** The other six answer a question about it. They may be
called more than once, so they must not change anything, draw random values, or call `emit` or
`debug`. `observe` and `legal` are asked only about a player whom `to_act` names, and never after the
end. `is_over`, `outcome` and `state` must work at any time.

Each match gets its own object. Keep everything about the match in `self`, and nothing in global
variables or class attributes. Many matches can run side by side in one process.

## What the library gives you

Import `NoConfig`, `hidden`, `Action`, `decimal`, `one_of`, `list_of` and `allow_any` from
`ergodiac.core.env`.

| Name | What it is |
|---|---|
| `self.config` | The settings of this match |
| `self.players` | The number of players. Seats are numbered from 0 |
| `self.rng` | Random values. See below |
| `self.emit(kind, payload, visible_to=...)` | Announces that something happened |
| `self.debug(text)` | Leaves a message that only the organiser sees |

You cannot write your own `__init__`. Use `setup`. The names in this table and the names of the
methods are taken, so keep the cards in `self.cards` and not in `self.state`. An event is copied when
you emit it, so you may change the payload afterwards. In a payload you can hide single values
with `hidden`, but not the whole payload. To tell only some players, use `visible_to`.

### Settings

Put the settings in a class based on `InputModel`, and name it in the brackets after `Environment`.
Give each one a default, limits and a description. `Field` comes from
[pydantic](https://docs.pydantic.dev/). An organiser's mistake then gets a clear message before the
match starts. A setting that depends on another can be checked with pydantic's `model_validator`.

A game without settings uses `Environment[NoConfig]`.

Every bot gets the settings at the start of the match, so they must not hold secrets, and `observe`
does not need to repeat them.

### Random values

Draw every random value from `self.rng`, never from Python's `random`. The same seed must always give
the same match.

```python
deck = list(range(52))
self.rng.stream("deck").shuffle(deck)
roll = self.rng.stream("dice").randint(1, 6)  # both ends are included
```

A stream also has `random()`, `choice(items)` and `sample(items, k)`. Use a different name for each
purpose. Then a change to one does not alter the others.

Do not loop over a `set` in a way that affects the match, because its order can differ between runs.
Do not use the time, files or the network.

### Plain data

Whatever you return from `observe` and `state`, or give to `emit`, must be plain data: numbers, text,
`True`, `False`, `None`, lists, tuples, and dictionaries whose keys are text. Sets, dates and NumPy
numbers are refused, with a message that says where they are. So are keys that start with `$`,
numbers that are not finite, and whole numbers beyond 2^53 - 1.

## Who acts

`to_act` returns the phase for each player who must act. The phase is a short name for what is being
asked, such as `bid`, so that a bot knows which question it is answering. It uses small letters,
digits and `_`.

- **Turns:** return one player, as in `{self.turn: "take"}`.
- **Everybody at once:** return several, as in `{0: "bid", 1: "bid"}`. None of them sees another's
  action first, and `apply` gets all the actions together.
- **A turn with several parts:** ask the same player again with another phase, such as `draw` and
  then `discard`.

Until the game is over, somebody must always act. Never ask a player who has forfeited.

## What a player sees

`observe` returns everything that the player may know and needs in order to act. Include what the
others did since the player's last turn. An organiser can choose to send events to the bots as well,
but a bot must be able to play without them.

Nobody is asked after the end, so no bot sees the last position. Each gets its own score, its rank
and the reason. Emit an event for anything about the end that a replay should show.

## Legal actions

An action is an object with a `kind` and the fields that you list. `legal` returns at least one rule:

| Rule | Allows, for example |
|---|---|
| `allow("fold")` | `{"kind": "fold"}` |
| `allow("bid", amount=integer(0, 5))` | `{"kind": "bid", "amount": 3}` |
| `allow("bid", amount=integer(0, 100, step=5))` | Only multiples of 5 |
| `allow("sell", price=decimal(0, 100, places=2))` | `{"kind": "sell", "price": 41.25}`, but not `41.255` |
| `allow("aim", at=number(0, 1.5))` | Any number in the range, such as `0.75` |
| `allow("play", card=one_of(hand))` | One of the listed values |
| `allow("discard", cards=some_of(hand, at_least=1, at_most=3))` | A list of different values |
| `allow("trade", orders=list_of(at_most=5, good=one_of(["tea"]), count=integer(1, 9)))` | `{"kind": "trade", "orders": [{"good": "tea", "count": 3}]}` |
| `allow_any("orders")` | Any fields at all. See below |

The library checks each reply before your game sees it, so `apply` never gets an illegal action. For
the same reason, everything that `legal` allows must work in `apply`. An action must have every field
in its rule and no others.

A player may have up to 1000 rules, and a field up to 1000 values. Give `one_of` and `some_of` a list
and not a set, because the order of a set can differ between runs.

The rules are sent to the player, so they must not reveal anything hidden.

**For a list of orders**, `list_of` gives a rule for each field of an order. Every order has exactly
these fields, and two orders can be the same:

```python
def legal(self, seat: int) -> list[LegalAction]:
    orders = list_of(
        at_most=5,
        side=one_of(["buy", "sell"]),
        quantity=integer(1, 10),
        limit=decimal(-10_000, 10_000, places=2),
    )
    return [allow("trade", orders=orders)]
```

A refusal names the order, such as `orders item 1: limit has more than 2 decimals`. The default action
is the shortest list, which is empty unless you set `at_least`. An order can hold numbers and listed
values, but not another `list_of` or `some_of`. [`examples/power_market.py`](../examples/power_market.py)
is a whole game of this kind.

A field called `at_most` or `at_least` needs a dictionary: `list_of({"at_most": integer(1, 9)}, at_most=5)`.

**Money and other decimals:** `decimal` allows only so many digits after the point. To make sums exact,
turn each value into whole units first, such as cents: `round(price * 100)`. Whole numbers in the
action itself, as in `price=integer(0, 10_000)`, are exact without that.

**When no rule can say what is allowed**, such as orders of which only some have a limit, use
`allow_any("orders")` and define `refuse`. It gets the raw action, in which only `kind` has been checked,
and returns why the action is illegal, or `None` if it is fine. Check everything there, including the
type of each field, because the action comes straight from a bot.

```python
def default_action(self, seat: int) -> dict[str, object]:
    return {"kind": "orders", "orders": []}


def refuse(self, seat: int, action: Action) -> str | None:
    if set(action) != {"kind", "orders"} or not isinstance(action["orders"], list):
        return "give a list of orders, and nothing else"
    return None
```

Remember that in Python `True` is also an `int`. Say what a bot can send in the docstring of the
game's module or class. `ergodiac games` prints it when you name the game. A program cannot make
such an action by itself, so a bot gets less help. Without `default_action`, a player whose bot
fails has to forfeit.

## Applying a turn

`turn` tells you what became of every player who was asked. Each is in exactly one of these:

| Field | Meaning |
|---|---|
| `turn.actions` | The action of each player who has one, by seat |
| `turn.forfeits` | The players who are out of the match from now on |
| `turn.faults` | The players whose bot failed, and how. Always empty unless you set `handles_faults` |

A fourth field, `turn.busy`, names the players in `faults` whose bot was still busy with an earlier request.

**Every game must deal with forfeits**, and you decide how they are punished. In a game for two, the
other player usually wins. In a larger one, play may go on without them. In a game for one, give a
score that is no better than doing nothing. Several players can forfeit in the same step, even all of
them. If `apply` keeps them, as in `self.out |= turn.forfeits`, then `to_act` and `is_over` can use it.

When a bot is late, crashes or sends an illegal action, the competition's settings normally decide:
the library uses a default action, or the player forfeits. Your game sees only the result.
[The rules for a match](../specs/match/README.md) say which failures lead to a forfeit. The
default action is the first legal one, with the lowest value in each field. Replace
`default_action(seat)` if that is a bad choice, or return `None` if there is no safe one. The player
then forfeits. Every request tells the player its default action, so it must not reveal anything hidden.

If your rules have their own penalty for a failed bot, set `handles_faults=True` in the properties.
`turn.faults` then holds `timeout`, `invalid`, `error`, `crash`, `protocol` or `limit_exceeded` for that
player, and `apply` decides what happens. The library then counts nothing and forfeits nobody, so say
when a player is out. Three things are easy to miss:

- An `error` is a mistake in the bot's code that costs it this one move. The bot goes on, unlike after a
  `crash`.
- A bot that is still busy with one late answer also misses the requests that follow. Your game gets
  a `timeout` for each of them, and `turn.busy` holds the player each time except the first. If one slow
  answer should cost only one penalty, skip the players in `turn.busy`.
- A bot that crashed is never started again. Your game gets a `crash` at each later request.

## Events

`emit` announces something that happened, for the replay and for bots that follow events:

```python
self.emit("bid_made", {"player": 0, "amount": 3})
self.emit("card_peeked", {"card": 7}, visible_to=[1])
```

A `kind` uses small letters, digits and `_`. If a public action happens, emit it: a replay that is
published during a match does not show the players' own actions.

## Hidden information

Two methods must be right, or your game leaks secrets.

- **`observe(seat)`** returns only what that player may know. Leave the rest out.
- **`state()`** returns everything. Put `hidden(value, seats)` around each value that some player may
  not know, with the players who do know it. Use `hidden(value, [])` if nobody does, as for a deck.

```python
def state(self) -> dict[str, object]:
    return {
        "hands": [hidden(hand, [seat]) for seat, hand in enumerate(self.hands)],
        "deck": hidden(self.deck, []),
        "pile": self.pile,
    }
```

Leave no secret out of `state()`, because the game checker can only see that you leak one that is
there. When a card becomes public, stop marking it. The two must agree: what the state shows a player should
be something that the game has told them, in an observation or an event. The number of items in a
hidden list is hidden as well, so give it separately if players know it.

The reverse holds as well. When an event reveals a card, show that card in the state too, as a pile or
as the last card that was played. Otherwise the checker takes the event for a leak, and somebody who
watches the replay cannot see the card. After the last step nobody is asked again, so tell the players
with `emit()` about anything that the last state newly shows them.

Hidden means hidden from the players and from a copy of the replay for one of them. The replay that a
match writes is for the organiser and shows everything. `ergodiac replay FOLDER --player 0` shows only
what player 0 could see. The organiser can also publish a copy that shows everything, so a card that
nobody saw may become public after the match.

## The score

`outcome` returns a score for each player, in seat order:

```python
Outcome(scores=(3, -1), reason="all_rounds_played")
```

- `scores` is a tuple, so write `tuple(self.points)` for a list. A higher score is better, unless the
  properties say `higher_score_wins=False`.
- `ranks` is optional. Give them if the scores alone do not say who did better, such as when a rule
  separates equal scores. In `ranks=(1, 2, 2, 4)`, equal players share a rank and the next is skipped.
- `reason` is a short name in small letters.
- `detail` can hold more plain data. It is published, so it must not hold secrets.

**It must work at any time after `setup`**, because a match can be stopped early, for example at
`max_steps`. Score the position as it stands. The library adds the players who forfeited.

## The properties

| Property | Meaning |
|---|---|
| `name` | A short name in small letters |
| `rules_version` | Raise it by one whenever a change could alter a match |
| `min_players`, `max_players` | How many can play |
| `higher_score_wins` | `True` unless a low score is better |
| `handles_faults` | `True` if `apply` has its own rule for a failed bot |
| `background_thinking` | `True` if a bot may go on thinking while it is not being asked. Otherwise it is paused |
| `max_steps` | When play stops. The default is 10,000 |
| `max_step_ms` | The time that your code may take for one step. The default is 1000 |
| `max_bytes` | The most data that your game may send for one step. The default is 262,144 |

A game that breaks a rule or a limit voids the match, and no bot is blamed. `max_step_ms` counts
processor time. A game that waits, such as for a file, may take ten times as long in all.

You can also set `Observation` to a class based on `OutputModel`. Each observation is then checked
against it, and its format is published, which helps the authors of bots.

## Try it

`connect` runs a game in your own process, with every check on:

```python
from ergodiac.core.boundary import Reply
from ergodiac.core.local import connect
from ergodiac.core.seeds import MasterSeed

host = connect(TakeStones, {"stones": 5})
position = host.start(2, MasterSeed.generate().game_seed())
while not position.over:
    for request in position.requests:
        print(request.seat, request.observation, request.legal)
    # The simplest player uses the default action. It is None in a game that has no safe one.
    position = host.step([Reply(seat=r.seat, action=r.default) for r in position.requests])
print(position.outcome)
```

`host.problem(seat, action)` says what is wrong with an action of your own, and `host.step` refuses
an illegal one. `Reply(seat=0, forfeit=True)` tries a forfeit, and `host.stop()` ends the match early
and returns the result. A mistake in your game raises `GameError`, which names the method and keeps
the original error.

## Play it

If your game class is `Dice` in `dice.py`, run these commands from the folder that holds the file:

```sh
ergodiac new dicebot --game dice.py:Dice
ergodiac match dice.py:Dice dicebot
```

## Test it

`new_game` makes a game that a test can take apart. Set up the position that you want, call the
methods yourself, and check what happens:

```python
from ergodiac.core.env import Turn
from ergodiac.core.local import new_game


def test_taking_the_last_stone_wins():
    game = new_game(TakeStones, TakeStonesConfig(stones=5), players=2)
    game.stones, game.turn = 2, 1
    game.apply(Turn(actions={1: {"kind": "take", "count": 2}}))
    assert game.outcome().scores == (0, 1)
```

Save the test as `test_take_stones.py` and import `TakeStones` and `TakeStonesConfig` from
`take_stones`. Install pytest and run the test:

```sh
uv pip install pytest
python -m pytest test_take_stones.py
```

The same `seed=` always gives the same match, and it is 0 unless you give another. Nothing checks the
actions here, so play some whole matches with `connect` as well.

## Check it

The game checker plays many random matches, and looks for the mistakes that are easy to make: a secret
that leaks, a legal action that fails, a match that never ends, a forfeit that breaks the game.
Run this from the folder where you unpacked the copy in [Your first bot](your-first-bot.md):

```sh
uv pip install "./ErgodiacCore-main/packages/engine[check]"
```

```python
from ergodiac.engine.check import check_game
from take_stones import TakeStones

report = check_game(TakeStones)
print(report)
assert report.passed
```

The same from a terminal, for a class in a file:

```sh
ergodiac check mygame.py:TakeStones --set stones=5
```

The report says what is wrong and gives the steps that show it. It also says how often each rule was
really tested, and what was not. A pass means that no match showed a fault, not that there is none.

- Define the game in a module of its own, so that the checker can also import it in a new process.
- Give it short settings, such as `check_game(TakeStones, {"stones": 5})`, if a match is long.
- If a rule uses `allow_any`, give some real actions, because the checker cannot guess the names of
  your fields: `examples=[{"kind": "orders", "orders": [{"good": "rope", "count": 1}]}]`. It tries
  them, and many changed copies of them.
  The command reads such a list from a JSON file: `--examples actions.json`.
- `matches=` plays more of them, and `seed=` plays others.
- If random moves end a match early, give the checker a `player=`. See below.
- If it never finishes, one of your methods probably has a loop that never ends.

### A game in which random moves end the match early

In some games a random player is out in the first turn. The checker then never sees the later phases,
and a pass says nothing about them. Write a function that makes sensible moves, and give it as
`player=`. It gets a `Request` from `ergodiac.core.boundary`, which holds what a bot would get: `seat`,
`phase`, `observation`, `legal` and `default`. It returns a legal action. Add
`from ergodiac.core.boundary import Request` to your game module, then put the function there too.
In the script that calls the checker, write `from take_stones import TakeStones, sensible`, and run
the last line of this there:

```python
def sensible(request: Request) -> dict[str, object]:
    stones = request.observation["stones"]
    return {"kind": "take", "count": stones % 4 or 1}


report = check_game(TakeStones, player=sensible, seconds=60, matches=1000)
```

```sh
ergodiac check mygame.py:TakeStones --player mygame.py:sensible --seconds 60 --matches 1000
```

Your function plays a quarter of the matches alone, and a quarter are random. In the others it starts,
and from some step on, one move in eight or every move is random. So it must also find a legal action
in a position that it would never reach itself. The same request must always get the same action: do
not use random numbers or remember earlier requests. If the function fails or returns an illegal
action, you get a `PlayerError`, which holds the request, and the game is not blamed.

`seconds=` says how long each check may take. The default is about ten seconds, and there are about
ten checks. A check stops at `seconds` or at `matches`, whichever comes first, so raise both for a long
run before an event. With either option, the report also lists the phases that were reached, and how
often. If one of your phases is not in the list, no check has tested it.

An organiser runs the same checker before an event. [`specs/games/README.md`](../specs/games/README.md)
lists the checks.
