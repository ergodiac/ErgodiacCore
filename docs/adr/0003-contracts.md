# ADR-0003: The contracts between games, bots and viewers

- **Status:** Proposed
- **Date:** 2026-12-25

## Context

Games, bots, the match runner and viewers are written by different people, and some are not in
Python. They meet only in a few contracts: the messages to and from a bot, the replay file, the
outcome of a match and the random numbers. A mistake in one is expensive to correct once bots and
stored replays depend on it.

## Options

Each row is a separate choice. The last column is the main alternative that we rejected.

| Choice | Why | Rejected |
|---|---|---|
| Pydantic v2 in `core` defines the messages and formats. The participants' SDK has no dependencies | One definition gives types, checks and schemas, and a bot needs nothing extra installed | msgspec: faster, but less widely known and with a smaller community |
| Input is strict and output is lenient | A misspelt field in a reply is reported, and an old viewer can read a newer replay | Strict everywhere: each new field would break every older reader |
| A replay with an unknown format version is refused | A clear error is better than a match shown wrongly | Reading as much as possible |
| Every replay step holds the full state | A viewer can jump to any step without the game's code | Storing only changes: smaller, but every viewer must rebuild the state correctly |
| Seeds are never written before the result | A seed reveals every hidden card, and an unfinished file may be read during the match | Writing the seeds at the start |
| ChaCha12 makes the random numbers, with a key derived for each use | Nobody can work out hidden cards from the numbers they see, and one seed does not reveal another | PCG64: faster, but not designed to resist prediction |
| Every request lists the legal actions, as values, ranges or lists of choices | A bot can play without knowing every rule, and an illegal reply can be explained | An explicit list of every action only: too long for bids, amounts and card orders |
| A score is required and a rank is optional | Every game can give a score, but ranks mean nothing in some games | Always requiring both |
| The game decides how a forfeit is punished | A fair penalty depends on the scoring | One fixed forfeit rule for every game |
| The published schema files are generated and checked in | Other languages can use them, and a change to a contract is visible in review | Documentation pages only: they cannot be checked by a program, and they go out of date |

## Decision

We adopt the choices in the first column. The specifications in `specs/` give the exact rules, and
`protocol/schemas/` holds the generated schemas.

A published output schema allows unknown fields in every object, including shared types that are
strict when Ergodiac receives them. A test checks this, and that the files match the types.

## Consequences

- A new optional field in an output is a compatible change. A removed field, a new meaning, or a new
  required field in an input needs a new version.
- A misspelt field in an output is not reported to its reader, so our own tests must catch it.
- Replays are larger than they need to be. Compression recovers part of this.
- A match that stops before its result leaves a replay without seeds, so it can be viewed but not
  re-run from that file alone.
- The SDK repeats a small part of the message handling, because it cannot import `core`. Tests must
  keep the two in step.
- JSON Schema cannot express rules that compare fields. Those stay in the specifications and in the
  Python checks.

We would look at this again if checking messages takes a noticeable share of a match, or if typical
replays become too large to store or to open in a browser.
