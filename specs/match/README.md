# The rules for a match

How the match loop turns facts and messages into a result. The facts come from
[the supervisor](../supervisor/README.md), the messages are in [the bot protocol](../protocol/README.md),
and the commands to a game are in [the rules for games](../games/README.md).

The key words "must" and "must not" are requirements. Two loops that get the same seed, the same facts
and the same settings must write the same steps and the same result, except for the times, every
`reason`, and the `code` of a bad line. A bad line can break several rules at once, and
[any of their codes](../protocol/README.md#failures) may be reported.

## Settings

| Setting | Usual value | Meaning |
|---|---|---|
| `observation` | `recent` | Whether bots are sent the game's events. `complete` sends none |
| `clock` | None | The [times](../protocol/README.md#time) |
| `failures` | 3 | The counted failure that makes a player forfeit |
| `missed_in_a_row` | 10 | So many requests in a row without an answer in time are a forfeit |

The last two are used only for a game without its own rule for failures.

## Starting

1. Ask the game for its description, with the settings. Wrong settings or a program that does not exist
   are errors of the organiser. There is no match, and no replay.
2. Write the replay's header.
3. Start every bot, and send `hello`. Wait for each `ready`, up to `handshake_ms` after that bot's own
   start. Ignore every line that is not `ready` or `error`.
4. Wait until every bot is ready or has failed, so that every failure is known. If all are ready, start
   the game, and write step 0. Otherwise call the match off: it is
   [void](#void-matches), with a fault for each bot that did not start.

| What happened before `ready` | Fault |
|---|---|
| The time ran out | `timeout` |
| The program ended, or sent `error`, with or without an `id` | `crash` |
| Its own command or files cannot be started, such as a missing file or one that is not a program | `crash` |
| It wrote too much | `limit_exceeded` |
| The system has no room for another program | `host_fault`, without a seat |

*Example.* A library prints `loading weights ...`, and then the bot sends `ready`. The bot has started,
and nothing is counted against it. If the same bot prints the line again before its first answer, that
request fails with `protocol`.

## One step

1. Write the step into the replay.
2. If the game is over, go to [the end](#the-end). If the [replay is full](#a-full-replay) or the
   [step limit](#the-step-limit) is reached, send `stop` to the game and go to the end.
3. Send every player the events of this step that they may see, masked for them, and any notices. This
   includes players who are not asked and players who are out.
4. Send an `act` to each player who is asked, with one start time for all. The requests of each player
   are numbered 1, 2, 3 and so on. Those that are never sent have numbers too, such as to a bot that has
   ended. Send nothing to such a bot.
5. Collect an [answer or a failure](#answers-and-failures) for each of them. Look at no answer until all
   are in or late.
6. Check each action against the rules of its request, and ask the game's `refuse` if the rule is `free`.
   If `refuse` fails or takes too long, the action is `invalid`, a note tells the organiser, and the match
   goes on. Otherwise a bot that is losing could look for an action that breaks `refuse`.
7. Decide [what each failure means](#what-a-failure-means), and send all the replies to the game together.
   A player who gets something other than the bot's own action also gets the notice `ergodiac.invalid`.

*Example.* Players 0 and 1 are asked at 0 ms, each with 200 ms, and player 0 has 300 ms in the bank.
Player 1 answers with an illegal action at 20 ms. Player 0 answers at 350 ms, which is in time and leaves
150 ms in the bank. The loop checks player 1's action only after 350 ms. Nobody can tell that player 1
was first, or that it failed.

### Time and the bank

The deadline of a player is the start of the step plus `per_move_ms` plus what is left in the bank. An
answer that takes longer than `per_move_ms` takes the rest from the bank, whether the answer is good or
not. After a deadline has passed, the bank is empty. The bank is kept in nanoseconds, and `bank_ms` is
rounded down.

## Answers and failures

The loop reads the bot's lines in order, up to the deadline. Each line is one of these:

| Line | Effect |
|---|---|
| An `action`, or an `error`, with the current `id` | It is the answer, and ends the request |
| An `action`, or an `error`, with the `id` of an earlier request to this bot | Dropped. It is counted, but is not a failure |
| `error` without an `id` | It ends the request with `crash`. The bot is stopped |
| Any other line: not a valid message, too long, or not asked for | A **bad line**. The request will fail with `protocol`, and the loop reads on |

**The answer ends the request, and the bad line does not.** The request then has one result:

| What the loop saw, in this order of importance | Result |
|---|---|
| The bot ended | `crash`, or `limit_exceeded` if it broke a limit |
| At least one bad line | `protocol`, with the code of the first one. An answer is not used |
| No answer by the deadline | `timeout` |
| An `error` with the current `id` | `error` |
| An action that is not legal | `invalid` |
| A legal action | `ok` |

A line that arrives between two requests is read at the next one. If there is no next one, it has no
effect. A bot can guess the next `id`, and answer before the request is sent. That answer counts, with an
elapsed time of 0. If it did not, the result would depend on which of the two came first.

The elapsed time of a failure runs to the fact that ended the request, or to the deadline.

*Example: three debug lines before an answer.* The allowance is 200 ms.

| Time | The bot writes | Effect |
|---|---|---|
| 0 ms | | Request 4 is sent |
| 30 ms | `card is 7` | A bad line. Request 4 will fail |
| 31 ms | `best move: 2` | The same request, so nothing more |
| 32 ms | `done` | The same |
| 33 ms | `{"type":"action","id":4,...}` | Request 4 ends: **one** failure, `protocol`. The action is not used |

If the first bad line ended the request, the second would fall into request 5 and the third into request
6. One mistake would be three failures, which is a forfeit.

*Example: two answers.* The bot answers request 4 twice. The first answer ends the request. The second
is read during request 5, has an earlier `id`, and is dropped. This holds however fast the second one
arrives, also if another player is still thinking about the same step.

*Example: a mistake in the bot's code.* The bot looks for a card that is not in its hand, and its code
fails. It catches the failure, and sends `{"type":"error","id":4,"message":"IndexError: ..."}`. Request 4
ends with `error`. The bot is not stopped, and gets request 5 as usual. If it had written a bad line
first, the request would end with `protocol` instead: still one failure.

## What a failure means

**A game with `handles_faults`** gets every failure as a `fault`, with the names above. The loop counts
nothing and forfeits nobody. If the bot [owed an answer](#which-failures-count) when the request was sent,
the fault also says that the bot was `busy`. One slow answer can make a bot miss several requests, and only
the game knows what that should cost by its rules. The request in which the loop learns that a bot has ended gets
`crash` or `limit_exceeded`. Every later request to that player gets `crash`.

**Any other game** gets one of these:

| Failure | The game gets |
|---|---|
| `crash` or `limit_exceeded` | A forfeit, at once |
| Any failure of a request without a default action | A forfeit, at once |
| The third counted failure in the match | A forfeit |
| The tenth request in a row that ended without an answer | A forfeit |
| Any other | The default action |

A bot is never started again, because it has lost what it remembered. A bot that is late goes on running.

### Which failures count

A failure counts if the bot answered in time, but wrongly: an `invalid` action, an `error` with the
`id`, or a `protocol` failure with an answer. A request that ended **without an answer in time** counts,
as `timeout` or `protocol`, **only if the bot owed no answer when the request was sent**.

- A request is **missed** if its deadline passes without its answer.
- A bot **owes an answer** if it has missed a request, and has not yet answered that request or a later
  one. A late answer counts here, although it is dropped. What matters is what had arrived when the new
  request was sent.
- The count of missed requests in a row goes up with every missed request, whether it is a counted
  failure or not. It goes back to 0 when a request gets its answer in time, legal or not.

*Example: one slow answer.* The allowance is 100 ms, and the bank is empty. The other player answers at
once. The bot needs 450 ms for request 2, and 1 ms for any other.

| Request | Sent | The bot | Result | Owed when sent? | Counted failures | Missed in a row |
|---|---|---|---|---|---|---|
| 2 | 0 ms | Thinks | `timeout` at 100 ms | No | **1** | 1 |
| 3 | 100 ms | Still thinks about 2 | `timeout` at 200 ms | Yes, 2 | 1 | 2 |
| 4 | 200 ms | The same | `timeout` at 300 ms | Yes | 1 | 3 |
| 5 | 300 ms | The same | `timeout` at 400 ms | Yes | 1 | 4 |
| 6 | 400 ms | Answers 2 at 450 ms, then 3, 4 and 5, which are dropped, then 6 | `ok` at 454 ms | Yes | 1 | 0 |

The bot goes on with one counted failure. It got four default actions, which is what the slow answer cost.

*Example: catching up.* If the same bot needs 50 ms for every other answer, it is still behind at request
6, because it has to work through 3, 4 and 5 first. It misses a few more, and none of them counts. It
answers in time again, unless it misses ten in a row before that.

*Example: other bots.*

| The bot | Result |
|---|---|
| Never answers | One counted failure. A forfeit at its tenth request |
| Is always late, by several requests | The same |
| Is slow at every fifth request, and catches up in between | One counted failure each time. A forfeit at the third |
| Prints its progress while it thinks for five times the allowance | One counted failure. A second one if it also prints in the request that it then answers in time. It goes on |
| Prints a line before each answer, and answers in time | One counted failure each time. A forfeit at the third |
| Writes rubbish and never an answer | One counted failure. A forfeit at its tenth request |
| Fails in its own code, and sends `error` with the `id` each time | One counted failure each time. A forfeit at the third |

## Events

- Each player gets the events that name them in `visible_to`, or that name nobody. Hidden values in the
  payload must be masked for that player before they are sent.
- Events are sent after every step, also to players who are out. They must not be kept until the next
  request, because a player who is out has none.
- The events of the last step are sent before `end`.
- Events that do not fit in one line are split over several `event` messages, in the same order.

*Example.* Player 0 is out after step 3 of 40. It gets the events of steps 4 to 40, one step at a time,
and then `end`.

## The step limit

The loop counts the times that the game was sent `step`. When that number reaches `max_steps` and the
game is not over, the loop sends `stop`. The outcome is the game's score of the position as it stands.
The match is `completed`.

*Example.* `max_steps` is 7. The replay holds steps 0 to 7, which are eight records. Step 7 is not `over`,
and lists requests that were never sent to a bot. A note for the organiser says that the limit was reached.

## A full replay

Before it asks the bots, the loop must check that the largest possible next step still fits in the
file. If it might not, the loop sends `stop`, as at the step limit. The room that is needed, for `n`
players who are asked now:

| | Needed |
|---|---|
| Bytes | The game's `max_bytes`, plus 210,000 for each of the `n` players |
| Values | 100,000, plus 10,300 for each of the `n` players |

If a player's default action needs more than that, count its size plus 1,000 bytes and 300 values. An
action takes more room in the file than on the line that the bot sent, because numbers and text can be
written in a longer way. The header and the steps may use 130,022,400 bytes and 9,600,000 values. The rest
is for the `result`, `seeds` and `footer`.

**The count must not depend on time.** Otherwise the same answers could stop at another step. Count 1,000
bytes for each entry in `actions`, in place of everything in it except the `action`.

**One bot must not be able to fill the file.** The recorded actions of one player may use half of the
bytes and values above, divided by the number of players. An action beyond that is `invalid`, with the
code `too_large`. *Example:* in a game with a `free` rule, 633 answers of the greatest length would fill a
file. A bot that is ahead could end the match that way. With two players, its share ends after about 158.

**A step must fit in a line.** An action is also `too_large` if it would take more than an equal share of
the line: 4,194,304 bytes, less the game's `max_bytes` and 1,000 for each of the `n` players, divided by `n`. The
share of the values is 100,000 divided by `n`, less 10. This matters only if more than nine players are asked
at once.

The check must come **before** the step. *Example of what goes wrong otherwise:* the game plays step 20,
and the file has no room for it. The last state in the file is that of step 19, with 4 and 8 points. The
score is that of step 20, 3 and 11. Nobody can explain it from the replay.

## Void matches

| Cause | Fault | Who is blamed |
|---|---|---|
| A bot did not start | `timeout`, `crash` or `limit_exceeded` | That bot |
| The game failed, sent something wrong or took too long | `game_error` | Nobody |
| The supervisor or the machine failed, or the replay could not be written | `host_fault` | Nobody |

- The `result` has the status `void` and no outcome, whatever the score was at the time.
- No `end` is sent, because there is no score. The loop closes the input of every bot.
- The seed is still written after the result, so that the organiser can look for the cause.
- If the game failed, the `result` holds the replies that it was sent last, in `last_actions`. They are not
  in any step, and the failure cannot be repeated without them.
- If the result cannot be written, the replay ends with a void `result` and a `host_fault`, which says why.
- A note names every seat whose own action was among them. A bot may have found a mistake in the game
  that it can use to escape a loss, and only the organiser can judge that.
- The loop plays one match and never starts it again. The caller decides that, with a new seed.

*Example.* Player 1 sends a legal action, and the game divides by zero. The match is void with
`game_error` and no seat, although player 1 moved last. The note names player 1.

## The end

1. Send each running bot its last events, and `end` with its own score and rank. `forfeited` is true for
   every player whom the outcome lists in `forfeits`. That includes players whom the game itself removed.
2. Close every input, and [stop every bot](../supervisor/README.md#stopping-a-bot).
3. Write the `result`, the `seeds` and the `footer`.

What a bot does after its last answer has no effect. A bot that exits before `end`, or has to be stopped
by force, has not failed.

