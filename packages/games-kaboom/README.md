# ergodiac-games-kaboom

Kaboom, a card game for bots. Your cards lie face down, and you have seen only one of them. Get rid of the
high ones, remember where the others are, and call Kaboom when you think that you have the lowest hand.

- The [rules](https://github.com/ergodiac/ErgodiacCore/blob/main/specs/games/kaboom.md), with every request and
  every event.
- A [guide to your first Kaboom bot](https://github.com/ergodiac/ErgodiacCore/blob/main/docs/kaboom-bot.md), which
  starts from an example.

`ergodiac` installs this package. `ergodiac games kaboom` shows the settings, and
`ergodiac match kaboom mybot otherbot` plays a match.

**Status:** pre-alpha. It works, but names may still change.

For contributors: **does not belong here:** imports from `ergodiac.engine`. A game never calls into the runner.

Part of [Ergodiac](https://github.com/ergodiac/ErgodiacCore). Licensed under Apache-2.0.
