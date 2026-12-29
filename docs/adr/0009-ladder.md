# ADR-0009: A ladder in one folder

- **Status:** Proposed
- **Date:** 2026-12-28

## Context

Organisers want many bots to play for days or weeks, and a ranking at any time. The computer may stop in
between, bots change, some never start, and a game can have a mistake. The library so far plays single
matches.

## Options

1. **One command and one folder.** Settings, bots and results are files that an organiser can see.
2. **A service with a database server.** It serves several computers at once, but nobody can try it out
   on a laptop in a minute.
3. **Only the parts, without a command.** Every organiser would write the same loop, and its mistakes.

## Decision

Option 1, on parts that a service can use as well.

- `ergodiac.engine.ladder` rates, pairs and remembers. `Ladder.next()` says which game to play, and
  `Ladder.add()` takes its result. It starts no process, so a service can play the games elsewhere.
- The memory is one SQLite file, which needs no new dependency. A result is written in one step after its game,
  and the leaderboard is computed from all the results. A change of the rules can therefore be applied to
  games of the past.
- `ergodiac ladder FOLDER` plays one game after another, each in a process of its own with a time limit.
  A game that hangs or crashes then ends alone.
- The bots of a ladder are the folders in `bots`. Their hash says whether there is a new version, so
  nobody has to announce one.
- The format of `--show --json` is not stable yet, as with the other commands.

## Consequences

- The ranked ladder tries the fence before the first game, after 30 minutes and after an unfinished
  game. This saves time at the start of each game, but a change to the system may go unnoticed for
  up to 30 minutes.
- One game at a time makes the clock fair without any thought about cores. A game of Kaboom between quick
  bots takes seconds, so a computer plays thousands in a day. More at once can come later without a change of the file.
- The leaderboard reads every result again after each round. That is fast for tens of thousands of games, but
  not for millions.
- Only one ladder can use a folder at a time. A second one stops with a message at the first game that
  both have played.
- Bots of strangers need Linux, `ranked = true` and a folder with the SDK.
