# ergodiac-sdk

Participant SDK: the `Bot` class and what a bot needs to run. This is a whole bot, for a game in which two
players take stones from a table and the last one to take wins:

```python
from ergodiac.sdk import Bot, run


class MyBot(Bot):
    def act(self, request):
        stones = request.observation["stones"]
        return {"kind": "take", "count": stones % 4 or 1}


if __name__ == "__main__":
    run(MyBot)
```

| You can use | It is |
|---|---|
| `request.observation` | What you see. The game's documentation explains it |
| `request.legal` | The moves that are legal now |
| `request.time_ms`, `request.bank_ms` | The time for this move, and what is left of your extra time |
| `request.default` | A safe move, if the engine names one |
| `request.random_action()` | A random legal move: a first bot in one line. In a game that does not list its choices, it is `request.default` |
| `self.info` | What the engine said at the start: your `seat`, the number of `players`, the game's `config`. It is a `dict`: `self.info["config"]` |
| `self.rng` | Random numbers that repeat when the match is repeated |

A bot can also have the methods `start(self)`, `events(self, events)` and `end(self, result)`. Do not store
anything under these names, such as `self.events = []`: that would hide the method.

- `print()` writes to the bot's log. `input()` and `breakpoint()` fail at once, because no keyboard is
  connected.
- An error in `act` costs that move, and an error in `events` costs the next one. `sys.exit()` counts as an
  error too. The game decides what a lost move means. An error at the start of the match ends the bot.
- The log says what went wrong. It also has a line for every move that the engine did not use, with the
  reason and what was played instead.
- `events` gets the game's events. What the engine itself says goes to the log.
- Whole decimals such as `2.0` are sent as integers. Numbers and arrays of NumPy become ordinary ones.
- If a move takes too long, the log says `Timeout`, and below it where your code was at that moment.

To look for a mistake, run the bot again with the messages it was sent in a match:

```sh
python -m ergodiac.sdk bot.py bot0.jsonl
```

There is then no time limit, and `print()`, `input()` and `breakpoint()` work as usual. What you add after the
two files goes to the bot, as its own arguments. `author_files` of `run_match`
[saves the messages](https://github.com/ergodiac/ErgodiacCore/blob/main/docs/running-a-match.md#helping-an-author).

- The names are those of the [protocol](https://github.com/ergodiac/ErgodiacCore/blob/main/specs/protocol/README.md),
  which is all you need to write a bot without this package.

**Status:** pre-alpha. It works, but names may still change.

For contributors: **does not belong here:** third-party dependencies, or imports from any other Ergodiac package. The SDK has **zero dependencies**, so that a participant can install it anywhere.

Part of [Ergodiac](https://github.com/ergodiac/ErgodiacCore). Licensed under Apache-2.0.
