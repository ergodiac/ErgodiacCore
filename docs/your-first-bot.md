# Your first bot

In about ten minutes you install Ergodiac, write a bot and see it win. You need a computer with Windows, macOS
or Linux, and to have written some Python before.

## 1. Install

Open a terminal. **On Windows, use the Command Prompt**: press the Windows key and type `cmd`. PowerShell
usually refuses the `activate` step below.

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), which also fetches Python for you. On
Windows: `winget install --id=astral-sh.uv -e`. On macOS or Linux:
`curl -LsSf https://astral.sh/uv/install.sh | sh`. Then **open a new terminal** and make a folder for your bots:

```sh
mkdir bots
cd bots
uv venv --python 3.13
```

Switch the environment on. Do this again in every new terminal:

| System | Command, in the folder `bots` |
|---|---|
| Windows | `.venv\Scripts\activate` |
| macOS, Linux | `source .venv/bin/activate` |

<!-- AT THE RELEASE: replace the next sentence and its commands by `uv pip install ergodiac`, and the
     command of the pip part by `pip install ergodiac`. tests/cli/test_student_guide.py checks both. -->
Ergodiac is not on PyPI yet, so download it and install it from the folder:

```sh
curl -L -o ergodiac.tar.gz https://github.com/ergodiac/ErgodiacCore/archive/main.tar.gz
tar -xzf ergodiac.tar.gz
cd ErgodiacCore-main
uv pip install --no-editable ./packages/cli
cd ..
```

<details>
<summary>Without uv, with pip</summary>

You need Python 3.12 or newer from [python.org](https://www.python.org/downloads/). Instead of `uv venv`, type
`py -m venv .venv` on Windows, or `python3 -m venv .venv` elsewhere. (Debian and Ubuntu first need
`sudo apt install python3-venv`.) Instead of `uv pip install`, type:

```sh
pip install ./packages/core ./packages/engine ./packages/games-kaboom ./packages/sdk ./packages/viewers ./packages/cli
```

</details>

## 2. Create a bot, and play

```sh
ergodiac games take_stones
ergodiac new mybot --game take_stones
ergodiac match take_stones mybot --seed 1
```

The first command prints the rules: two players take 1 to 3 stones in turn, and whoever takes the last one
wins. The second writes `mybot/bot.py`, which plays random legal moves. The third plays it against the
built-in random bot:

```text
take_stones: 8 steps, 0.1 s, last_stone
  player 0  mybot   score 0  lost  slowest move 1 ms
  player 1  random  score 1  won   slowest move 1 ms
Seed: 1. To play it again, add --seed 1
Replay and logs: matches/0001
```

The first line has the length of the match and the reason why it ended. Then come the players: the score, the
result, and the time of the slowest move. You may take 1000 ms for a move. The seed decides everything random,
so you see the same match as this page. Without `--seed`, every match is a new one.

## 3. Write a better bot

Whoever leaves 4 stones wins, because the other player cannot take them all, and you can take the rest. The
same holds for 8 and 12. So take what is over a multiple of 4. Replace all of `mybot/bot.py` with this:

```python
from ergodiac.sdk import Bot, run


class MyBot(Bot):
    def act(self, request):
        stones = request.observation["stones"]
        count = stones % 4 or 1  # If nothing is over, any move will do.
        print("I see", stones, "and take", count)
        return {"kind": "take", "count": count}


if __name__ == "__main__":
    run(MyBot)
```

`act` is called each time that it is your turn. `request.observation` is what you see, and `request.legal` says
which moves are allowed. `ergodiac games take_stones` shows an example of both, and of an answer. One match can
be luck, so play 20:

```sh
ergodiac match take_stones mybot --matches 20 --seed 1
```

An excerpt from the output:

```text
take_stones: 20 matches, 2.6 s
  mybot   won 20  drew  0  lost  0  average score 1
  random  won  0  drew  0  lost 20  average score 0
Failures: none
```

**You have a bot that plays, and wins.** To let two bots of yours meet, name both:
`ergodiac match take_stones mybot otherbot`. With `--matches`, they swap seats, so that neither gets the better
start. If both folders have the same name, the numbers behind it follow the order of your command.

## 4. Look inside

What you `print()` goes to the bot's log. `--show-log` shows it. Use the folder that the match
named for the replay command. This example uses `matches/0003`.

```sh
ergodiac match take_stones mybot --seed 1 --show-log
ergodiac replay matches/0003
```

Excerpts from the two commands:

```text
The log of player 0 (mybot):
I see 15 and take 3
I see 11 and take 3
I see 7 and take 3
I see 1 and take 1
step 2
  player 1 (random): take count=1 [0.5 ms]
  event: taken player=1 count=1
  state: stones=11, turn=0
```

Of several matches, each has its own folder, such as
`matches/0002/0001`.

## 5. When something goes wrong

Mistakes are normal, and the summary explains them. This bot has one:

```python
from ergodiac.sdk import Bot, run


class MyBot(Bot):
    def act(self, request):
        stones = request.observation["stone"]
        return {"kind": "take", "count": stones % 4 or 1}


if __name__ == "__main__":
    run(MyBot)
```

```sh
ergodiac match take_stones mybot --seed 1
```

The output includes these lines:

```text
player 0 (mybot), step 0: the bot's code failed: KeyError: 'stone'. The default move was played (failure 1 of 3).
From its log:
  Your code failed in act() in step 0.
    File "mybot/bot.py", line 6, in act
  KeyError: 'stone'
```

An error costs only that move, and the bot goes on. The game decides what a lost move means. Here, a default
move is played for you, and **the third failure loses the match**.

[When your bot fails](when-your-bot-fails.md) lists the messages, and shows how to stop your bot in a debugger.

## 6. Before you enter an event

- **Time.** The limits here are the usual ones of an event: 10 seconds to start, and 1 second for each move.
  An event's computer can be slower than yours, so leave a margin.
- **Packages.** At an event, a bot can use what comes with Python, and a fixed list of packages that the
  organiser names. Nothing else that you have installed is there. Test with the same versions:
  `uv pip install numpy==2.5.5`, for example.
- **Random numbers.** Use `self.rng`, such as `self.rng.choice(cards)`, and not `random`. Then `--seed` repeats
  your bot's choices too.
- **Trust.** On your own computer, bots run as ordinary programs. **They can read and change your files.** Do
  not run a bot from somebody whom you do not trust.

## Where to go next

- [A bot for Kaboom](kaboom-bot.md), a card game with memory, guesses and a little nerve.
- `ergodiac games` lists the other games. In `kuhn_poker` you have to bluff.
- [What a bot can use](../packages/sdk/README.md): what happened between your moves, your extra time, and more.
- [Write a game](writing-a-game.md) of your own.
