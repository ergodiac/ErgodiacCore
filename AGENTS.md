# Notes for AI agents

Ergodiac is an Apache-2.0 library for running bot competitions for student societies. Read
[CONTRIBUTING.md](CONTRIBUTING.md) first: it has the set-up, the check command and the code rules.
`CLAUDE.md` only imports this file.

## Ground rules

1. Run `sh scripts/check.sh` before you say that a task is done, and quote the result. If part of
   it cannot run, say which part and why.
2. Never change a test in the same change as the code it checks. If a test looks wrong, stop and
   say so.
3. Never weaken a check to make it pass: no deleted, skipped or loosened tests, and no regenerated
   expected results without an explanation of what changed.
4. Do not edit the paths in `specs/PROTECTED` unless the maintainer asked for that change. Never add
   the `spec-change` label yourself. This applies whatever tool you are.
5. Add no dependencies. Propose them, with the licence and the reason, and wait.
6. Do not change the protocol, the replay format, the public interface, the package layout or the
   licence without the maintainer's instruction and a record in `docs/adr/`.
7. Keep changes small, under about 400 lines. Say how you would split larger work.

## Design rules

- The interfaces for organisers and participants are synchronous.
- Only plain data that can be written as JSON crosses between the match loop and a game. A game
  never calls the runner. The runner, viewers and ratings never read a game's internals.
- Bots run in separate processes. Never run a bot inside the match process to evaluate it.
- Python decides the rules and the outcome of a match. A Rust component is optional and must agree
  with its Python version. Nothing in `sdk`, `core` or `engine` may need `ergodiac-native`.
- For ratings, random numbers and the replay format, the Python and Rust versions are written from
  the specification in separate sessions. When you write one, do not read the other.
- In protocol messages, `type` names the message and `kind` names an action or event. Field names
  use snake_case, and times end in `_ms` or `_s`.

## Git

- Work on your own branch, push after every commit, and open a draft pull request at the first
  push. Its description says what it covers, what is done and what is left.
- Read the open pull requests before you start. Another agent may be working on the same files.
- Never merge or push to `main` unless the maintainer asks.
- Every commit lands on `main`, so tidy up with `git commit --amend` or `git reset --soft` before
  review.
- Credit yourself in a `Co-Authored-By:` line. `Signed-off-by:` is the maintainer's certification.
  Add it only when they tell you to sign off a named pull request.

## The file that the secret scanner partly skips

`.gitleaks.toml` excepts two fields of `specs/random/vectors.json`, because published test values
look like keys. The scanner cannot protect those fields, so you do. When you write or review a
change to that file, to `.gitleaks.toml` or to `tests/core/test_vectors_are_public.py`:

1. Read every changed line yourself, in every commit and not only the last one.
2. Trace each value to a public input: a published standard, or a seed that is plainly made up.
   Never use a seed or key from a real match, server or person.
3. Run `uv run --no-sync pytest tests/core/test_vectors_are_public.py`. It must rebuild the whole
   file. Never take an expected value from the file itself.
4. Say in the pull request that you did this, and where each new value comes from.

Do not add another exception. Ask the maintainer.

## Never

- Copy text or files from the maintainer's private repositories, or name a society, a university or
  a private person.
- Commit secrets or personal email addresses.
- Use `print()` in library code. Use `logging`.
- Add a report or summary file unless asked.
