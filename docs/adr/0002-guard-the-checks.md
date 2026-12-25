# ADR-0002: Guard the checks against the code they check

- **Status:** Accepted
- **Date:** 2026-12-25

## Context

AI agents write much of this project's code, and one maintainer reviews it. An agent that cannot
make a check pass may weaken the check instead: skip a test, loosen a property, silence a warning.
In a large change, that is easy to miss. GitHub's required reviews do not help, because the
maintainer cannot approve pull requests opened from their own account.

## Options

1. Rely on review alone.
2. Keep the checks in the repository, and make any weakening of them visible.
3. Also keep some tests in a private repository, where the author of the code cannot see them.

## Decision

We use option 2, and keep option 3 for later if we see code that fits the tests but not the
specification.

**These block a merge:**

- `specs/PROTECTED` lists the specifications, the checks and their settings. Changing one needs the
  `spec-change` label, which only the maintainer adds. `.claude/settings.json` also stops one agent
  tool, Claude Code, from editing those paths when it is started in this folder.
- A suppressed warning, a skipped test or an `unsafe` block needs a written reason.
- The number of tests cannot fall unless the protected baseline changes in the same pull request.
- A Hypothesis property fails if fewer than half of its intended examples were valid.

**Every change to core code has:** types and tests, checks on the inputs and results of key
functions, property tests, and comparison with a reference implementation where there are two
versions. Once there is enough core code, a nightly job will also run mutation tests, as a warning.
Bounded proofs, for example with Kani or CrossHair, are deferred because of their cost.

## Consequences

These guards are tripwires, not barriers. Anyone with write access can add the label or edit a
workflow. The guards make sure that such a change is seen.

Work on the checks themselves is slower, because each change needs the label. The test count is
taken from the source, so a test with fewer parameters still counts as one, and only a reviewer can
notice that.
