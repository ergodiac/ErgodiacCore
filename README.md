# Ergodiac

Ergodiac is an open-source library for running bot competitions for student societies.
Participants write a bot in Python, test it on their own computer, and enter it in a tournament.
Organisers configure a game, or write their own.

**Want to write a bot?** Start with [Your first bot](docs/your-first-bot.md). It takes about ten minutes. Then try
[Kaboom](docs/kaboom-bot.md), our card game.

**Status: pre-alpha.** You can write a bot and play it on your own computer. You can also
[write a game](docs/writing-a-game.md), check it, and [run a match](docs/running-a-match.md) from Python
or [a ladder](docs/running-a-ladder.md) that ranks many bots.
Nothing is published on PyPI yet.

## What is planned

- More turn-based games after Kaboom. Batch trading games come later.
- A small SDK with no dependencies, so that a bot is easy to install and run.
- Bots that run as separate processes, with time and memory limits.
- Replays, ratings and leaderboards.

Python is the main language. A few parts will also have an optional, faster Rust version.

## Layout

| Path | What it holds |
|---|---|
| `packages/` | The Python packages. Each has a README that says what belongs there |
| `crates/` | The Rust code behind the optional `ergodiac-native` package |
| `protocol/` | Message schemas and test messages, for bots in any language |
| `specs/` | Specifications and expected results that the code is checked against |
| `examples/` | Small games that show how to write one, and a bot for Kaboom |
| `docs/adr/` | Decisions about the design, and the reasons for them |
| `scripts/` | The check command and the checks it runs |

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Report security problems as described in
[SECURITY.md](SECURITY.md), not in a public issue.

## Licence

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
