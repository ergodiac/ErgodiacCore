# Running a match

One call plays a match between bots and writes its replay.

```python
from pathlib import Path

from take_stones import TakeStones

from ergodiac.core.local import connect
from ergodiac.engine import BotEntry, MatchRequest, run_match

request = MatchRequest(
    bots=(
        BotEntry(name="Ada", folder=Path("bots/ada")),
        BotEntry(name="Grace", folder=Path("bots/grace")),
    ),
)
report = run_match(request, connect(TakeStones, {"stones": 21}), Path("match.jsonl"))

if report.result.outcome is None:
    print("No result:", report.result.notes)
else:
    print(report.result.outcome.scores)
```

Each bot has a folder of its own, and is started with `python bot.py` from inside it. Another `command`
can be given in `BotEntry`. The first bot is player 0.

The call takes as long as the match does. It is an ordinary function, and also works in a notebook.

## The settings

They are all in `MatchRequest`. These matter most:

| Setting | Usual value | Meaning |
|---|---|---|
| `clock` | 10 s to start, 1 s for each move | `Clock(handshake_ms=..., per_move_ms=..., bank_ms=...)`. The bank is extra time for the whole match |
| `memory_mb` | 512 | The most memory for each bot |
| `processes` | 32 | The most processes and threads for each bot |
| `failures` | 3 | A bot that fails this often forfeits, unless the game has a rule of its own |
| `ranked` | `False` | Whether the match counts. It is then refused unless the bots are fenced in |

A match has no result if a bot does not start, or if the game fails. `report.result.faults` says which
player was at fault, if any. [The rules for a match](../specs/match/README.md) give every case.

## Can a bot read my files?

| Your computer | What holds |
|---|---|
| Linux with `bwrap` and `systemd` | Bots are fenced in. A bot sees its own folder and Python, and has no network |
| Any other | **Bots can read your files, and the secret seed of the match.** Only run bots you trust |

The first match tries out whether the fence holds, which takes about a second. If something does not
hold, a warning in the log says what and why. On Debian and Ubuntu, `sudo apt install bubblewrap` installs
what is needed. Ubuntu 24.04 also needs `sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0`.

A ranked match runs only behind the fence, with a processor core for each bot. A bot then sees only the
files that count towards its version. Names that start with `.` and folders called `matches` do not.

The fence separates bots from your files. It does not replace a separate computer for the bots of
strangers: they still share the computer's kernel.

Behind the fence, a bot has the standard library of Python only. To offer more, pass
`launcher=Fence(shown={"/packages": Path("...")})`, from `ergodiac.engine.supervisor`. Bots find the packages after
`sys.path.append("/packages")`.

## Matches side by side

Run each match in a process of its own, and give each one other cores:

```python
from ergodiac.engine.supervisor import Fence

run_match(request, game, replay, launcher=Fence(cores=[0, 1]))
```

## Helping an author

`author_files=Path("logs")` keeps what each bot was sent, and what it wrote to standard error, in a folder
that exists and is empty. Give each author only the files of their own bot: `bot0` belongs to player 0. They
can repeat the match for their bot alone:

```sh
python bot.py < bot0.jsonl
```

If the bot uses `ergodiac.sdk`, `python -m ergodiac.sdk bot.py bot0.jsonl` does the same without a time limit. The
keyboard is then free for `breakpoint()`.

## Look at a replay

```sh
ergodiac replay match.jsonl
ergodiac replay match.jsonl --player 0
```

This shows every step as text: who acted, what they did, what went wrong and what changed. The end gives
the scores and the reason. `--player 0` leaves out what player 0 could not see. `--full` shows the whole
state in every step. It works for every game, and for a match that is still running.

## Was the replay changed?

`play_again` plays the match again from the replay, without the bots, and compares every step.

```python
from ergodiac.core.replay_file import read_replay
from ergodiac.engine.match import play_again

with Path("match.jsonl").open("rb") as file:
    replay = read_replay(file)
difference = play_again(replay, connect(TakeStones, {"stones": 21}))
print(difference or "Every step is the same.")
```

The replay holds the seed and everything hidden. Do not publish it while the seed or a player's hidden
cards still matter.
