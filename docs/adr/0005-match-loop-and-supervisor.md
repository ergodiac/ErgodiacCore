# ADR-0005: How a match is run

- **Status:** Proposed
- **Date:** 2026-12-26

## Context

A match runs programs that other people wrote. They can be slow, crash, print rubbish or try to cheat.
The result must depend only on what the bots answered and on whether they were in time. It must not
depend on which of two lines the engine happened to read first. A bot must also not see the seed, the
unfinished replay or another bot.

It has to work on a student's laptop with Windows, macOS or Linux, and inside a notebook.

## Options

1. **Two parts: a supervisor that runs the bots and reports facts, and a loop that decides what they
   mean.** Each can be tested without the other, and the supervisor can later be rewritten in Rust. The
   facts need a specification of their own.
2. **One loop that also handles the processes.** Less code. Every rule about a failure must then be
   tested with real programs and real time, and such tests fail now and then.
3. **Each bot in a container.** Strong protection on every match. It needs an image for each bot and
   another program on each machine, and it starts slowly. It is too much for a laptop.

Inside option 1 there were these choices:

| Choice | Why | Rejected |
|---|---|---|
| Two ordinary threads for each bot, one that reads and one that writes | It works the same on all three systems and inside a notebook | `asyncio`: it cannot be started inside a loop that already runs, as in a notebook |
| The reading thread notes the time of arrival | A busy loop cannot make a bot late | The loop notes it |
| A bot's answer ends a request, and a bad line does not | The number of failures does not depend on timing | Ending the request at the first bad line |
| A timeout counts towards a forfeit only if the bot owed no earlier answer | One slow answer is one failure, although it also misses the next requests | Counting every timeout |
| On Linux, bots are fenced in with `bubblewrap` inside a systemd scope | No administrator rights when it runs, no image and no background service | Limits on time and memory only: a bot could then read the seed from the runner's memory |
| Extra packages for bots come from one folder, which the organiser fills once for an event | Everybody has the same, and it can be recorded in the replay | Each bot brings a list: the server would install what strangers choose |
| If a bot does not start, the match is called off, and the failure counts against that bot | The other players do not get a result from a distorted game | Playing on without it |
| A bot is paused while it is not being asked, unless the game allows it to think then | It must not work on information that is out of date, and writing background code is not what a match should test. It cost less than 0.1 ms for a request on Linux, Windows and macOS | Allowing it everywhere, which needs no code |
| A game with its own rule for failures is told of every missed request, and whether the bot was still busy with an earlier one | Only the game knows what a slow answer should cost by its rules | Telling it only of the first |

## Decision

We take option 1 with these choices. The supervisor never decides what a failure costs, and the loop
never handles a process. The rules are in [specs/supervisor](../../specs/supervisor/README.md) and
[specs/match](../../specs/match/README.md).

## Consequences

- The loop can be tested with a scripted supervisor, without processes and without waiting.
- A match that was not void can be played again from its replay, because every reply is in it.
- Only Linux has a fence. A ranked match is refused on Windows and macOS. Other matches run
  there, with a warning that a bot can read the user's files.
- Organisers must install one more package on a Linux machine that runs ranked matches.
- A knock-out event must decide what a called-off match means for the opponent.
- A bot must finish its work before it answers. What it leaves for later is done in the time of its next
  request.
- The fence shares the system's kernel with everything else. Bots from strangers should run on a machine
  that holds nothing valuable, as a second layer.
- A game runs in the runner's process, so a game that never returns stops the runner. A program that
  plays many matches should run each in a process of its own, with a limit on the whole.
- Processor time cannot be the clock yet. A bot that sleeps would need a second limit.

We would look at this again if the fence fails on a common Linux system, or if threads add a delay that
matters next to the time for a move.
