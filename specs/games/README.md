# Games

The exact rules between a game and the match runner. [`docs/writing-a-game.md`](../../docs/writing-a-game.md)
is the guide for authors, and [ADR-0004](../../docs/adr/0004-games.md) has the reasons.

The key words "must" and "must not" are requirements.

## The three rules

1. **Only JSON crosses between the runner and a game.** A game must behave the same in the runner's
   process and in its own.
2. **A game never calls the runner.** It gets no access to bots, clocks, files or logs. It may use the
   library's own helpers, such as random numbers.
3. **The runner never sees the game's own objects.** Neither do viewers or ratings. They use what is
   in the answers below.

## A match

The runner sends commands, and the game answers each one. `ergodiac.core.boundary` defines them.

| Command | When | Answer |
|---|---|---|
| `describe` | Before a match, with the settings | What the game is, the settings with defaults filled in, and its formats |
| `start` | Once | The position after the deal |
| `refuse` | For an action that a `free` rule allowed | Why the action is illegal, or `null` |
| `step` | While the game is not over | The position after the step |
| `stop` | Instead of a step, to end early | The result of the position as it stands |

`start` carries the game's own seed, which is derived from the master seed. The game must never get
the master seed or a bot's seed.

### A step

1. The runner collects a reply from each player who was asked. It checks each action against the
   `legal` rules of that request, and asks `refuse` if the rule is `free`.
2. It decides what a failure means, by [the rules for a match](../match/README.md), and sends one
   reply for each request:
   - an `action`, which is legal. It may be the default action, used in place of a bad reply;
   - a `fault`: `timeout`, `invalid`, `error`, `crash`, `protocol` or `limit_exceeded`. Only a game with
     `handles_faults` gets one, and it alone decides what each costs. It also says whether the bot was
     still `busy` with an earlier request when this one was sent;
   - a `forfeit`. The player is out of the match from now on.
3. The game applies all the replies together.
4. It answers with the new position: the events and draws of this step, the whole state, who must act
   next, and the result if the game is over.

The runner counts the steps. After `max_steps` it sends `stop`. It also does so if the replay has no
room for another step. The requests in the last position are then not sent to the bots.

### What the game must do

- Its answers must depend only on the settings, the number of players, the seed and the replies.
- Each player may be asked at most once in a step. A player who forfeited must not be asked again.
- Somebody must be asked until the game is over, and nobody after that.
- Every action that `legal` allows must be accepted. So must the default action.
- `refuse` must give a reason for every action that the game cannot apply, whatever is in it.
- A result must be given at the end and after `stop`, with one score for each player. Its `forfeits`
  must include every player who forfeited.
- `observe`, `legal`, `default_action` and `refuse` are asked only about a player who must act now.
- A game with a `free` rule must define `refuse`.
- Answering a question must not change the match, draw a random value or announce an event.
- The state must hold every value that is a secret from some player, marked with who knows it.
- Nothing else may reveal to a player what the state marks as hidden from them: not an observation, a
  legal rule, a default action, a reason, an event or the result, and not who is asked next.
- The state must not show a player anything that the game has not told them.
- If a step tells a player something that was hidden, the state after it must show it to them as well.
  A card that is turned over is an example: keep it in the state as a pile, or as the last card.

## The checks on every answer

The runner makes these on every answer, also in local runs. A failure voids the match, and no bot is
blamed.

| Check | Limit |
|---|---|
| Size of a position | `max_bytes`, which is 262,144 unless the game says otherwise, and at most 1,048,576 |
| Size of any other answer | `max_bytes`. For `describe` it is 1,048,576 |
| The bytes `,`, `[` and `{` in an answer | 100,000 |
| Format | Exactly the fields in `ergodiac.core.boundary`. An unknown field is an error |
| Numbers and text | As in a replay: finite, integers within 2^53 - 1, no half of a surrogate pair |
| Depth of the game's data | 64 levels |
| Names of the game, kinds, phases and fields | `^[a-z][a-z0-9_]{0,63}$` |
| Legal rules | Up to 1000 for a player, with up to 1000 values in a field and up to 1000 items in a list. A list of objects holds no other list with rules. [Decimals](../protocol/README.md#decimals) have limits of their own |
| Properties | Up to 1000 players and 1,000,000 steps, and `min_players` is not more than `max_players` |
| Markers for hidden values | Only in the state and inside event payloads, and well formed. A whole payload cannot be one, because a bot is always sent an object. To hide that something happened, name the players in `visible_to` |
| Players | They exist, and they follow the rules above |
| The default action | It is legal. The game's side also asks `refuse` about it if its rule is `free` |
| The actions in a step | They are legal. This is the runner's part, so the match is not voided |

The runner also measures `start`, `step`, `refuse` and `stop`. The match is void if one of them takes more
than `max_step_ms` of processor time, or more than ten times `max_step_ms` in all. A `refuse` that fails or
is too slow does not void the match: the action is `invalid`, and the organiser is told. The first does not
punish a game because the machine is busy. The second catches a game that waits for something. A game
in the runner's process is measured only when it returns.

## The checker

A game must pass the checker before it is used in an event. No game is excused from a check. A pass
means "tested", not "proved".

| Code | What must hold |
|---|---|
| `answers` | Every answer passes the checks above, and no method fails |
| `repeatable` | The same settings, seed and replies give the same bytes, also in a new process with another hash seed |
| `questions` | Asking `to_act`, `observe`, `legal`, `default_action`, `refuse`, `is_over`, `outcome` or `state` again gives the same answer, and changes nothing that follows |
| `legal` | Every action that the rules allow is accepted, at the ends of each range and inside it |
| `refuse` | For a `free` rule, any JSON is either refused with a reason or applied without a failure |
| `ends` | A match of random legal actions ends within `max_steps` |
| `score` | `stop` gives a valid result after any step |
| `forfeits` | The game goes on to its end within `max_steps` when any player forfeits at any time, and with every fault if it handles them |
| `separate` | Matches that take turns in one process give the same bytes as matches that run alone |
| `secrets` | If two matches look the same to a player, by the markers in the state and that player's own actions, then the player is asked at the same moments, and the observations, legal rules, default actions, reasons, events and the result's `reason` and `detail` are the same |
| `markers` | If two matches have told a player the same, by observations, legal rules, default actions, events, their own score and that player's own actions, then the state shows that player the same |
| `speed` | No step takes longer than `max_step_ms` |

For `secrets` and `markers`, the checker plays a match, changes one random draw or one action of one
player, and plays everything else in the same way again. A pair of matches counts only up to the
point where the two differ for the player in the way that the rule allows. The report must say how
many pairs counted, because a check with none has shown nothing.

If two matches differ in what a player is told but in no hidden value, they differ in something
public, such as a roll that everybody heard. That is not a failure. The other action comes from the
rules, or for a `free` rule from the examples and what `refuse` allows. So the checker cannot see a leak
of a secret that the state does not hold.

These it also cannot see, or sees only by chance:

- a mistake that needs a rare value, a rare position or a long match. The report says so if it left
  out the later part of long matches;
- a mistake in a `free` rule behind an action that was never tried. The checker needs examples of real
  actions, and a game in which it found none that `refuse` allows, except the default, does not pass;
- what the state shows to a player who is never asked again, before the end of the match;
- what the result of a match that was stopped early reveals. The match is then over;
- settings other than the ones that it was given;
- whether the scores make sense, such as a player who gains by leaving;
- a method that never returns. The checker then waits for ever, so stop it from outside.
