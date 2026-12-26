# ADR-0006: Errors, default actions, lists and decimals in the protocol

- **Status:** Accepted
- **Date:** 2026-12-26

## Context

Nothing has been released, and nobody has written a bot yet. So protocol version 1 can still change.
Later, each of these changes would need version 2, and a new library for every bot.

Trying to write a first bot showed four gaps:

- A mistake in a bot's code, such as looking for a card that is not there, ended its match. It is the
  most common failure of a new bot.
- A bot was not told which action is played for it when it fails, although that action is often a good
  answer when it has nothing better.
- A game could not say "a list of up to 5 orders, each with a side, a quantity and a price". It could
  only say that anything goes, check the orders itself, and explain them in its own document. No library
  could then suggest a legal action, and the game checker needed examples.
- The advice to authors protected standard output only. A forgotten `input()` takes a message away.

## Options

**A mistake in a bot's code**

1. **`error` gets an optional `id`.** With it, the bot has no move for that request and goes on. The
   mistake is an ordinary failure with a name of its own. The bot may go on with confused notes.
2. The bot stops, as before. Nobody can overlook the mistake, but one rare case costs the whole match.
3. The bot's library sends a random legal action and tells nobody. Mistakes stay hidden, and a bot
   escapes the penalty.

**Lists and decimals**

1. **Two more rules, `list_of` and `decimal`, one level deep.** Every library for bots must know two
   more forms.
2. Only `list_of`, with prices in whole cents. Authors of bots would write `4125` for 41.25, and forget
   it once each.
3. Neither. Each game with orders repeats the same checks, and its bots get no help.

## Decision

We take the first option of each.

- `error` with the `id` of the open request is the failure `error`, and costs that move. **The game
  decides the penalty.** A game with `handles_faults` gets the fault and decides alone, and the library
  counts nothing. Any other game keeps the usual rule: the default action, and a forfeit at the third
  counted failure. Without `id`, `error` is a crash, as before.
- `act` has an optional `default`, the game's default action for the request.
- `{"max_items": 5, "each": {...}}` allows a list of objects, and `each` has a rule for every field. A list
  inside a list is not allowed.
- `{"min": 0, "max": 100, "integer": false, "places": 2}` allows a number with at most 2 decimals.
- The specification tells authors to protect standard input as well as output.

The protocol's number stays 1, and so does the replay's `format_version`. After a release, a new kind of
rule changes both.

## Consequences

- A library for bots can catch a mistake, report it and go on. A bot without a library can do the same.
- `default` is told to the player, so it must not reveal a secret. The game checker tests that.
- A program can make a legal action from the rules alone, unless the game uses `free`.
- `free` stays for the rare game that these rules cannot describe.
- A number with decimals is a double. It has `places` decimals if it is the double nearest to a decimal
  number of that length, so `0.07` and `41.1` pass although neither is exact in binary.

We would look at this again if a game needs a list inside a list, or if bots often go on after an `error`
in a state that makes the match worthless.
