# ADR-0008: A sensible player and more time for the game checker

- **Status:** Proposed
- **Date:** 2026-12-27

## Context

The game checker plays matches of random legal moves. In some games these end within a turn, because a
random player soon breaks a rule that puts it out. The checker then never sees the later phases, and its
pass says nothing about them. Kaboom is such a game: with random moves, the deck is often empty after the
first turn.

## Options

1. **The author gives a function that makes sensible moves.** The author knows the game, and usually has a
   simple bot already. A mistake in the function must not be blamed on the game.
2. **The checker learns by itself which moves lead further.** Nothing to write, but slow, and hard to
   explain when it fails.
3. **The game makes long matches likely**, by weights for its random moves. Every game would carry something
   that only the checker needs.

## Decision

Option 1. `check_game(player=...)` takes a function from the `Request` of `ergodiac.core.boundary` to a legal
action, and `ergodiac check` takes its place with `--player`. `seconds=` and `--seconds` change the time for
each check. With either, the report lists the phases that were reached.

- Matches are of four kinds: the player alone, random moves alone, and two mixtures that start with the
  player. The random ones stay, because a sensible player never tries what a game must refuse.
- The same request must get the same action, so that a failure can be repeated and shortened. The checker
  tests this first.
- A mistake of the player raises `PlayerError` with the request in it.
- Without these options, nothing changes.

## Consequences

- An author can see from the report whether a phase was tested at all.
- With a player, `ends` also fails a game that never ends when the player makes the moves. That is stricter
  than `specs/games/README.md`, which speaks only of random moves.
- The function gets the request of the library and not that of the SDK, because `engine` does not depend on
  the SDK. Both have `phase`, `observation` and `legal`, so one function can often serve for both.
