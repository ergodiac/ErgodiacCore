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
| `self.info` | What the engine said at the start: your `seat`, the number of `players`, the game's `config` |
| `self.rng` | Random numbers that repeat when the match is repeated |

A bot can also have the methods `start(self)`, `events(self, events)` and `end(self, result)`.

- `print()` writes to the bot's log. `input()` fails at once, because no keyboard is connected.
- An error in `act` costs that move, and an error in `events` costs the next one. The game decides what a
  lost move means. The log says what went wrong. An error at the start of the match ends the bot.
- The names are those of the [protocol](https://github.com/ergodiac/ErgodiacCore/blob/main/specs/protocol/README.md),
  which is all you need to write a bot without this package.

**Status:** it works, but names may still change. Pre-alpha, and nothing is published yet.

**Does not belong here:** Third-party dependencies, or imports from any other Ergodiac package. The SDK has **zero dependencies**, so that a participant can install it anywhere.

Part of [Ergodiac](https://github.com/ergodiac/ErgodiacCore). Licensed under Apache-2.0.
