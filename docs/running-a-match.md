# Running a match

One call plays a match between bots and writes its replay. Start in the folder `bots` from
[Your first bot](your-first-bot.md), with the environment switched on. Copy
[`examples/take_stones.py`](../examples/take_stones.py) from the folder you downloaded. If you
installed from PyPI, save the linked file as `take_stones.py`.

| System | Command |
|---|---|
| Windows | `copy ErgodiacCore-main\examples\take_stones.py take_stones.py` |
| macOS, Linux | `cp ErgodiacCore-main/examples/take_stones.py .` |

Make two bots in a subfolder:

```sh
mkdir bots
ergodiac new bots/ada --game take_stones
ergodiac new bots/grace --game take_stones
```

Each folder has a `bot.py` that uses `ergodiac.sdk`. **On Linux, do
[Packages for the bots](#packages-for-the-bots) first**, because bots behind the fence see only what you
offer them. Without the folder `packages`, the program prints `No result` and says that the bots ended
with code 1. Then delete `match.jsonl` before you try again.

Save this as `run_match_example.py` and run it with `python run_match_example.py`.

```python
from pathlib import Path

from take_stones import TakeStones

from ergodiac.core.local import connect
from ergodiac.engine import BotEntry, MatchRequest, run_match

packages = Path("packages")
request = MatchRequest(
    packages=packages if packages.is_dir() else None,
    bots=(
        BotEntry(name="Ada", folder=Path("bots/ada")),
        BotEntry(name="Grace", folder=Path("bots/grace")),
    ),
)
game = connect(TakeStones, {"stones": 21})
replay = Path("match.jsonl")
report = run_match(request, game, replay)

if report.result.outcome is None:
    print("No result:", report.result.notes)
else:
    print(report.result.outcome.scores)
```

Each bot has a folder of its own, and is started with `python bot.py` from inside it. Another `command`
can be given in `BotEntry`. The first bot is player 0.

Choose a new replay filename for each match. An existing replay raises `FileExistsError`.

The call takes as long as the match does. It is an ordinary function, and also works in a notebook.

## The settings

They are all in `MatchRequest`. These matter most:

| Setting | Usual value | Meaning |
|---|---|---|
| `clock` | 10 s to start, 1 s for each move | `Clock(handshake_ms=..., per_move_ms=..., bank_ms=...)`. The bank is extra time for the whole match |
| `memory_mb` | 512 | The most memory for each bot |
| `processes` | 32 | The most processes and threads for each bot |
| `failures` | 3 | A bot that fails this often forfeits, unless the game has a rule of its own |
| `packages` | `None` | A folder of Python packages for the bots. [See below](#packages-for-the-bots) |
| `ranked` | `False` | Whether the match counts. It is then refused unless the bots are fenced in |

A match has no result if a bot does not start, or if the game fails. `report.result.faults` says which
player was at fault, if any. [The rules for a match](../specs/match/README.md) give every case.

## Can a bot read my files?

| Your computer | What holds |
|---|---|
| Linux with `bwrap` and `systemd` | Bots are fenced in. A bot sees its own folder, Python and the packages that you offer, and has no network |
| Any other | **Bots can read your files, and the secret seed of the match.** Only run bots you trust |

The first match tries out whether the fence holds, which takes about a second. If something does not
hold, a warning in the log says what and why. On Debian and Ubuntu, `sudo apt install bubblewrap` installs
what is needed. Ubuntu 24.04 also needs `sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0`.

A ranked match runs only behind the fence, with a processor core for each bot. A bot then sees only the
files that count towards its version. Names that start with `.` and folders called `matches` do not.

The fence separates bots from your files. It does not replace a separate computer for the bots of
strangers: they still share the computer's kernel.

## Choose a bot supervisor

Ergodiac can use a Python or a Rust supervisor to run the bots. Both follow the same rules and use
the same fence. Rust records when bots answer more accurately when the computer is busy. Matches
take much the same time.

The Rust supervisor is for Linux on x86-64 and ARM64. Install Rust first, then run these commands in
a copy of the Ergodiac repository. The optional package `ergodiac-native` is unavailable on PyPI.

```sh
uv sync --locked --all-packages
uv pip install --no-deps --python .venv/bin/python ./packages/native
uv run --no-sync ergodiac --version
```

Run the second command again whenever you update your copy. Ergodiac cannot tell an old build from
a new one yet, because the version stays 0.0.0 until the first release.

Ordinary `uv run` keeps the package. `uv sync` removes it, so use `uv sync --inexact` to keep it
when updating the environment.

Ergodiac uses Rust automatically on Linux when the package is installed, and uses Python when it
is absent. Set `ERGODIAC_SUPERVISOR=rust` to require Rust. If the package is missing, the match
stops with an error. If the package is a different version from the engine, the match also stops
with an error. Set `ERGODIAC_SUPERVISOR=python` to choose Python even if the package is installed.
The first line of the replay names the supervisor in `supervisor.implementation`.

## Packages for the bots

Behind the fence, a bot has only the standard library of Python. To offer more, install it once into a
folder, with the environment that runs the matches:

```sh
uv pip install --target packages --compile-bytecode --link-mode copy numpy==2.5.5
```

Then set `packages=Path("packages")` in `MatchRequest`. Every bot of the match can `import numpy`, and none
can change the folder. The replay names the packages and their versions, with a hash of their files, so tell
participants the same versions. With NumPy, the usual limits are enough.

Bots that use `ergodiac.sdk` need it in the folder as well. It is not published yet. If you followed
[Your first bot](your-first-bot.md), run this from the folder where you unpacked the repository:

```sh
uv pip install --target packages --compile-bytecode --link-mode copy ./ErgodiacCore-main/packages/sdk
```

If your copy is elsewhere, change the path in the command. In `packages`, open the folder whose
name starts with `ergodiac_sdk-` and ends with `.dist-info`. Delete its `direct_url.json`, which
contains the full path of your copy. Every bot could read it.

- **Do not leave out `--compile-bytecode`.** Bots cannot store the compiled files themselves, so each of them
  would compile everything again at every start. NumPy then took 0.22 s to import instead of 0.07 s.
- A bot can read everything in the folder. Some files hold the path of the folder and of your Python, so
  make it in a place whose name gives nothing away.
- `--link-mode copy` gives the folder files of its own. Otherwise uv may link them to its cache, and a change
  in one place is then a change in both.
- Install into a new folder for each event, and do not change it while matches run. **Do not use a folder for
  ranked matches after bots have used it without the fence.** They could have changed the compiled files,
  which the hash leaves out.
- A match is refused if the folder holds a link, or a module named like one of Python's own, such as
  `random.py`: every bot would get that one instead. Packages that need a `.pth` file, such as those
  installed with `--editable`, do not work.

Without the fence, bots find the same packages. They also find everything else that is installed for your
Python, and could change the folder. A bot that works there may therefore lack a package behind the fence.

## Matches side by side

On Linux, run each match in a process of its own and give each one different cores. Use
`request`, `game` and `replay` as in the first program, with a fresh game and replay path each time.

```python
from ergodiac.engine.supervisor import Fence

run_match(request, game, replay, launcher=Fence(cores=[0, 1]))
```

Two numbers can be threads of one core, and then count as one. `Fence(cores=[0, 1]).cores` says how many bots
get a core of their own.

## Helping an author

Pass `author_files=Path("logs")` to `run_match` to keep each bot's requests and standard error.
Create a new log folder for each match. Earlier log files raise `FileExistsError`. Give each author
only the files of their own bot: `bot0` belongs to player 0. They can repeat the match for their bot alone:

```sh
python bot.py < bot0.jsonl
```

If the bot uses `ergodiac.sdk`, `python -m ergodiac.sdk bot.py bot0.jsonl` does the same without a time limit. The
keyboard is then free for `breakpoint()`.

If the match offered packages, use the same versions. On macOS or Linux, put `PYTHONPATH=packages`
in front of the command. In Windows Command Prompt, run `set PYTHONPATH=packages` on its own line
first. You can also use an environment that has the packages.

## Look at a replay

```sh
ergodiac replay match.jsonl
ergodiac replay match.jsonl --player 0
```

This shows every step as text: who acted, what they did, what went wrong and what changed. The end gives
the scores and the reason. `--player 0` leaves out what player 0 could not see. `--full` shows the whole
state in every step. It works for every game, and for a match that is still running.

## Was the replay changed?

`play_again` uses the recorded seed and replies to check that the game gives the same steps and any
recorded outcome. It cannot tell whether player names were swapped in the header or the match was
made void afterwards. The organiser must compare the header and result with the match they set up.
It also cannot always tell whether an answer really came too late, if the game went on in the same way,
or for which fault a player forfeited. In a replay that is almost as large as the limit allows, it may
miss that the last few steps were cut off.
If the match was called off before the first step or by a host fault, the check cannot tell whether
the result blames the right player. It raises `RerunError` when it lacks what it needs to check
the replay, such as a known answer code or a way to verify a full-replay stop from another version.

```python
from pathlib import Path

from take_stones import TakeStones

from ergodiac.core.local import connect
from ergodiac.core.replay_file import read_replay
from ergodiac.engine.match import play_again

with Path("match.jsonl").open("rb") as file:
    replay = read_replay(file)
difference = play_again(replay, connect(TakeStones, {"stones": 21}))
print(difference or "Every step is the same.")
```

To check a bot package, install the same version again and use `read_packages` from
`ergodiac.engine.supervisor` to compare its hash with the one in the replay.

The replay holds the seed and everything hidden. Do not publish it while the seed or a player's hidden
cards still matter.
