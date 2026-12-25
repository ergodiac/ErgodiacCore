# ADR-0001: Record architecture decisions

- **Status:** Accepted
- **Date:** 2026-12-25

## Context

Someone who joins the project later should be able to see what was decided and why, without having
to ask the person who decided it.

## Options

1. Keep decisions in private notes. This is the least work, but contributors cannot see them.
2. Use a wiki. It is visible, but it is not reviewed or versioned with the code.
3. Keep one short file for each decision in this repository.

## Decision

We use option 3. Records are in `docs/adr/`, numbered in order, and follow
[the template](template.md). We write one for a change to the public interface, the bot protocol,
the replay format, the package layout, the licence or the security model. Small or easily reversed
choices do not need one.

## Consequences

A pull request can point to the reasons behind a rule. An accepted record is not rewritten: a new
record replaces it. After the first six records, we will check whether the template is worth its
effort.
