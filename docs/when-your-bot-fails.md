# When your bot fails

`ergodiac match` says which player failed, in which step, why, and what it cost. Below that is the most useful
part of the bot's log. The whole log is in the folder of the match: `bot0.log` belongs to player 0.

The log also says which move was played instead: `The engine did not use a move from your bot in step 2`.

A failure costs that move only. The game decides what a lost move means. A game without a rule of its own plays
the default move, `request.default`, and the third failure loses the match.

## What the messages mean

| Message | What to do |
|---|---|
| `KeyError: 'stone'` | Any error of Python looks like this. The log names the line. Here, `request.observation` has no such name: `ergodiac games NAME` shows the right ones |
| `act() returned None` | A `return` is missing, perhaps at the end of an `if` |
| `illegal move: count is outside 1 to 3` | Look at `request.legal`. What is allowed can change during a match |
| `illegal move: take needs the field count` | The name of a field is missing or misspelt in your answer |
| `illegal move: kind is not one of: take` | The game has no such move, or it is not allowed now |
| `no answer within 1000 ms` | Your bot was too slow or stuck. In a short game this may be the only message. See below |
| `It forfeited, because it missed 10 requests in a row` | Your bot never came back from one move. Look for an endless loop |
| `EOFError: EOF when reading a line` | `input()` does not work in a match. See [the debugger](#stop-and-look) |
| `EOFError: breakpoint() needs a keyboard` | A `breakpoint()` is still in the code. It does not work in a match either |
| `SystemExit: None` | Your code called `exit()` or `quit()`. To give up a move, return `request.default` |
| `you stored a list in self.events` | `start`, `act`, `events` and `end` are names of methods. Use another name for the value |
| `the bot stopped: it ended with code` | The program itself ended. A bot is not started again, so the match is lost |
| `did not start: start() failed: TypeError` | The error is in `start`, so there was no match. The same holds for `__init__` |
| `did not start: it ended with code 1` | Python cannot run the file, for example because a bracket is missing. The log names the line |
| `did not start: it ended at once, without playing` | The last two lines of the file are missing. They start the bot, with `run(MyBot)` |
| `ModuleNotFoundError: No module named 'nunpy'` | The name is misspelt, or the package is not installed in this environment |
| `hides Python's own module random` | Your bot's folder has a file with the name of a module of Python. Rename the file |
| `there is no bot 'mybot' here` | You are in another folder. Go to the one that holds `mybot` |

If the terminal does not know the command `ergodiac`, switch the environment on again, with the
[`activate` step](your-first-bot.md#1-install).

Running `python mybot/bot.py` or using your editor's Run button does not start a match. Use
`ergodiac match` to send the bot a game to play.

## Your bot is too slow

```python
import time

from ergodiac.sdk import Bot, run


class MyBot(Bot):
    def act(self, request):
        time.sleep(1.5)
        return request.random_action()


if __name__ == "__main__":
    run(MyBot)
```

An excerpt from the output:

```text
player 0 (mybot), step 0: no answer within 1000 ms. The default move was played (failure 1 of 3).
From its log:
  Timeout (0:00:01)!
    File "mybot/bot.py", line 8 in act
```

The log says where your code was when the time ran out. That is often the slow part.

- **You cannot think ahead.** A bot is paused from its answer until its next turn, unless the game says
  otherwise. A thread that goes on in the background stands still too, and then uses the time of your next move.
- **A late answer is dropped**, but the bot still has to finish it. Meanwhile it can miss the next moves as well.
  They are played for you, and all of them together count as one failure. Ten missed moves in a row lose the
  match.
- **Prepare early.** Load files and build tables in `def start(self)`. You have 10 seconds for the start.
- **Stop in time.** `request.time_ms` is your time for this move. `request.bank_ms` is what is left of your extra
  time for the whole match, if the event gives any.

## Play the same match again

The summary of a match ends with its seed. Repeat the command with `--seed` and the same bots **in the same order**, and
you get the same cards and the same first player. Your bot makes the same choices if it takes random numbers only
from `self.rng`. After a failure in a series, the summary prints the whole command that repeats that match.

## Stop and look

A match has no keyboard and does not wait. So run your bot alone, with the messages that it was sent in a match.
There is no time limit then. Put `breakpoint()` where you want to stop:

```python
from ergodiac.sdk import Bot, run


class MyBot(Bot):
    def act(self, request):
        stones = request.observation["stones"]
        breakpoint()
        return {"kind": "take", "count": stones % 4 or 1}


if __name__ == "__main__":
    run(MyBot)
```

Use the folder that the match named. For example, if it named `matches/0001`, run:

```sh
python -m ergodiac.sdk mybot/bot.py matches/0001/bot0.jsonl
```

`bot0` is player 0. If your bot was player 1, take `bot1`. The debugger waits for a command: `p stones` shows a
value, `n` runs the next line, `c` goes on to the next stop and `q` quits. The lines that start with `{"type"` are
your bot's answers. The messages are the old ones, whatever your bot answers now.

Remove `breakpoint()` before the next match.
