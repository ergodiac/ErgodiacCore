# Running a ladder

A ladder lets many bots play again and again, and ranks them. It needs one folder:

```text
myladder/
  ladder.toml        the settings
  bots/
    ada/bot.py       one folder for each bot
    grace/bot.py
    alan/bot.py
    lee/bot.py
  packages/          what the bots may import (only if you need it)
```

Two lines in `ladder.toml` are enough:

```toml
game = "kaboom"
players = 4
```

You need at least as many bots of different authors as `players`. Then start it:

```sh
ergodiac ladder myladder
```

It plays until you stop it with Ctrl+C. The same command goes on where it was, even after a power cut.
`--rounds 10` stops it after ten rounds.

## Read the leaderboard

It is shown at the end, and at any time with `ergodiac ladder myladder --show`, also from another
terminal. `--show --json` is for programs.

```text
place  bot    points  range        games
    1  grace   2.125  0.00 - 3.00      4  could be 1 to 4, provisional
    2  alan    1.875  0.00 - 3.00      4  could be 1 to 4, provisional
    3  ada     1.500  0.00 - 3.00      4  could be 1 to 4, provisional
    4  lee     0.500  0.00 - 3.00      4  could be 1 to 4, provisional
```

- **Points** are the average for a game. At a table of four, the best player gets 3, and the others 2, 1
  and 0. Players who are equal share.
- **The range** says how sure this is. It gets narrower with every game. While two ranges overlap, either
  bot may be the better one, which `could be 1 to 2` says in words.
- A place is **provisional** for the first 80 games. Do not trust the range before that: a few games can be
  alike by luck, and it is then far too narrow.
- After a **new version** of a bot, its old results still count for a while. Until it has played many games,
  its points and range say more about the old version, and `provisional` counts the
  games of all versions.

[The rules of the ladder](../specs/ladder/README.md) say exactly how bots are paired and ranked.

## Change something while it runs

You can change the folder `bots` at any time. The ladder looks at it before every game.

| You | The ladder |
|---|---|
| add a folder | lets the new bot play from the next round |
| replace the files of a bot | goes on with the new version. Results of old versions count less, once there are many |
| remove a folder | lets the bot play no more. If the folder comes back, so do its results |

Copy a new version to another place first. Then move the old folder out of `bots`, and the finished one in.
If the old one is still there, `mv` refuses, or puts the new folder inside it. If you copy file by file, a
game may start with half of the files. In an unranked game that is already running, a bot goes on with what
the folder holds. If it needs a file that you have just moved away, it may forfeit that game, and the game
counts.

A bot that often does not start is **paused**, so that it does not spoil the games of others. It plays
again with a new version, or after `ergodiac ladder myladder --resume ada`.

While the ladder runs, a folder without `bot.py`, or one that cannot be used, only makes that bot sit out.
The ladder says why. If too few bots are left for a table, it waits up to a minute for the others to come
back, and then stops. If bots are missing because they are paused, the ladder stops at once. Start it again
when they are there: it goes on where it stopped.

## The settings

All of these may be left out, except for the first two. In `[clock]`, give all three times or none.

```toml
game = "kaboom"       # as for `ergodiac match`, so also "mygame.py:MyGame"
players = 4           # at each table
ranked = true         # needs the fence and one processor core per player
seconds = 900         # a game that takes longer is stopped, and counts for nobody

[config]              # the settings of the game: see `ergodiac games kaboom`
turn_cap = 150

[clock]               # the time limits, in thousandths of a second
handshake_ms = 10000  # to start
per_move_ms = 1000    # for each move
bank_ms = 0           # extra time for the whole match

[rules]               # the settings of the ladder
provisional = 80

[authors]             # two bots of one author never meet. Name only bots that have a folder
ada = "Ada"
ada_two = "Ada"
```

For a game named `dice.py:Dice`, the ladder looks for `dice.py` in the folder you run the command from.
If you see `Missing: own_core`, use `ranked = false` for bots you trust.

The game and the number of players cannot change later. For others, start a ladder in a new folder.
**Change the settings of the game or the time limits only if you must**: the old results stay, although
they came from another game.

## Bots that you do not trust

Without `ranked = true`, bots are ordinary programs. They can read your files, and those of other bots. With
it, every bot is behind [the fence](running-a-match.md#can-a-bot-read-my-files), which needs Linux and a
processor core for each player.

A ranked ladder tries the fence before the first game and again after 30 minutes, or after a game
that does not finish. If something changes on the computer in between, such as a system update,
up to 30 minutes of games may miss the change. Keep the system as it is while a ranked ladder runs.

Behind the fence, a bot has only what comes with Python, and not even `ergodiac.sdk`. Offer it in the folder
`packages`, as in [Packages for the bots](running-a-match.md#packages-for-the-bots). **Without it, bots that
use the SDK do not start**, and get no points for it. So try one round with your own bots before you
let others in.

## Look at a game

The ladder prints only the points of a game. To see why a bot lost, such as a crash or a move that came too
late, look into the folder of that game. It is in `games`, named after its table, its number and its match:

| File | What is in it |
|---|---|
| `replay.jsonl.gz` | the whole game |
| `bot0.jsonl.gz` | what the bot in the first seat was sent |
| `bot0.log` | what this bot wrote to standard error |

The files are compressed. A game of Kaboom takes about 0.1 MB. Open a replay from its game folder:

```sh
ergodiac replay replay.jsonl.gz
```

Give an author only the files of their own bot. You may delete old folders: `ladder.sqlite` has the
results, and the settings and time limits of each game. That file is the only thing you must keep, so copy
it now and then while the ladder is stopped.
