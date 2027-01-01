# ergodiac

This package provides the `ergodiac` command and installs the other Python packages.

```sh
ergodiac games                              # the installed games, and the rules of each
ergodiac new mybot --game take_stones       # a bot that already plays
ergodiac match take_stones mybot            # a match against the random bot
ergodiac match take_stones mybot --matches 20     # who is better?
ergodiac replay matches/0001                # what happened, step by step
ergodiac check mygame.py:MyGame             # look for mistakes in a game of your own
```

`ergodiac check` needs one more package: `pip install "ergodiac-engine[check]"`.

New here? Read [Your first bot](https://github.com/ergodiac/ErgodiacCore/blob/main/docs/your-first-bot.md).

A bot is a folder with a `bot.py`, or one `.py` file. A game is a name, or a place such as
`mygame.py:MyGame`. A package adds its own games in the entry point group `ergodiac.games`.

`ergodiac match` keeps the replay, what each bot was sent and what it wrote in `matches/0001`. To
look for a mistake in your bot, play that match again for your bot alone, with
`python -m ergodiac.sdk mybot/bot.py matches/0001/bot0.jsonl`. Then `breakpoint()` works too.

Bots run as ordinary programs with your own rights, so only run bots that you trust.

**Status:** pre-alpha. Names may still change.

```sh
pip install ergodiac
ergodiac --version
```

For contributors: **does not belong here:** logic that a library user would also need. That belongs in the package it concerns.

Part of [Ergodiac](https://github.com/ergodiac/ErgodiacCore). Licensed under Apache-2.0.
