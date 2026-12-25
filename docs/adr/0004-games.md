# ADR-0004: How a game is written

- **Status:** Proposed
- **Date:** 2026-12-25

## Context

Organisers write games, and many are students who do so once. A game may be faulty, and on a hosted
platform it may be hostile. Bots, replays and rankings must be able to rely on it all the same.

## Options

1. **One class with eight questions, and a fixed order of a step.** Easy to learn, and the library can
   check everything. An author cannot change the order or run many matches in one object.
2. **A small low-level interface, with this class as a convenience on top.** More freedom, and two
   things to learn, document and test.
3. **An existing interface, such as PettingZoo or OpenSpiel.** Familiar to some. The first is made for
   training, and ties games to its releases. The core of the second is C++.

## Decision

We take option 1. The runner talks to a game only in JSON, through `ergodiac.core.boundary`.

## Consequences

- A game runs in the runner's process or in its own, without a change.
- Every answer is written and read as JSON, also in one process. It costs time on every step, and
  finds mistakes on the author's own computer.
- A low-level way in can be added later without a change to existing games, because the runner knows
  only the commands and answers.
- The names and meanings of the eight methods are hard to change once games exist.
- Continuous-time games need a class of their own. This one works in steps.
- Training a model needs very many matches, for which this is slow. An adapter, or a fast version of
  one game that is tested against the ordinary one, can be built on top.

We would look at this again if several authors have to work around the fixed order.
