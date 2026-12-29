# Contributing to Ergodiac

Thank you for thinking about contributing. The project is at an early stage. Decisions about the
design are recorded in [docs/adr/](docs/adr/).

## Ways to help

- **Report a bug** with the bug template.
- **Propose a game, a feature or a change** with the proposal template. A small fix can go straight
  to a pull request. Please open a proposal first for anything that changes the public interface,
  the bot protocol or the replay format.
- **Improve the documentation**, especially examples for organisers and participants.

## Set up

You need [uv](https://docs.astral.sh/uv/), which also installs Python. You need
[Rust](https://rustup.rs/) to work on `crates/` or `packages/native` and to run the `supervisor` check.

```sh
uv sync --all-packages       # create .venv with every Python package and the tools
uv run ergodiac              # prints the version
sh scripts/check.sh python   # format, lint, types, imports and tests
```

`scripts/check.sh` with no arguments runs everything that CI runs. The `rust` and `repo` parts
need two more tools, which `sh scripts/install_tools.sh` downloads into `.tools/` on Linux.
`sh scripts/check.sh supervisor` runs the engine and command tests with the Rust supervisor in a
separate environment. It runs only on Linux. On Windows, run the scripts in Git Bash.

CI tests pull requests on Linux and Windows. It tests macOS after the merge, because GitHub's macOS
runners are often unavailable. The tests use Python 3.12, the oldest version that every package
supports. On Linux they also run on Python 3.15, the newest.

## Make a change

1. Create a branch from `main`, named like `feat/short-name`.
2. Make one change, with its tests.
3. Run `sh scripts/check.sh`.
4. Open a pull request and fill in the template.

### Commits

Pull requests are merged by rebase, so **every commit lands on `main` as you wrote it**. Combine
commits such as "fix typo" into the commit they fix before you ask for a review.

The first line follows [Conventional Commits](https://www.conventionalcommits.org/) and has at most
72 characters: `fix(sdk): accept an empty hand`. The types are `build`, `chore`, `ci`, `docs`,
`feat`, `fix`, `perf`, `refactor`, `revert` and `test`.

### Sign-off

This project uses the [Developer Certificate of Origin](https://developercertificate.org/) 1.1. By
signing off a commit, you certify that you wrote it, or otherwise have the right to submit it under
the project's licence. There is no contributor licence agreement.

`git commit -s` adds the line, which must carry the same email address as the commit's author:

```text
Signed-off-by: Your Name <your-id+your-username@users.noreply.github.com>
```

To sign off all the commits on a branch, run `git rebase --signoff origin/main`, then
`git push --force-with-lease`. A pull request cannot be merged while a commit has no sign-off.

The history is public and permanent. We suggest using your GitHub noreply address, as above, and
keeping "Keep my email addresses private" switched on in your GitHub settings.

## Code rules

- **Namespace.** Never add `ergodiac/__init__.py` or `ergodiac/games/__init__.py`. Several packages
  share those two folders, and an `__init__.py` in one package hides the others.
- **Imports.** `.importlinter` says which package may import which. The SDK imports no other
  package and has no dependencies.
- **Python.** Ruff formats and lints. basedpyright checks types. Docstrings use the Google style.
- **Rust.** `unsafe` is forbidden in every crate. Code goes in `crates/native-core` or
  `crates/native-supervisor`. `crates/native-py` only exposes Rust code to Python.
- **Exceptions need a reason.** A suppressed warning or a skipped test needs a written reason:
  `# noqa: S311  # reason: seeded generator for test data`, or
  `#[allow(dead_code, reason = "...")]` in Rust.
- **Tests stay.** CI fails if the number of tests falls, or if a Hypothesis property passes while
  testing almost nothing.
- **Protected paths.** `specs/PROTECTED` lists the specifications and the checks. A pull request
  that changes one needs the `spec-change` label, which the maintainer adds after reading it.
- **Dependencies.** Propose a new dependency before you add it, with its licence and the reason.
- Write British English, in plain sentences.

## Conduct, security and licence

Everyone who takes part follows the [code of conduct](CODE_OF_CONDUCT.md). Report security problems
as described in [SECURITY.md](SECURITY.md).

The project is licensed under [Apache-2.0](LICENSE). Unless you say otherwise, anything you
contribute is under the same licence, as section 5 of the licence sets out.

One maintainer currently reviews and merges all changes.
