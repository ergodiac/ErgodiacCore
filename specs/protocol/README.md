# Bot protocol

How the engine and a bot talk to each other. It is all you need to write a bot in any language.
[`example.jsonl`](example.jsonl) is a whole match as one bot sees it, with one
`{"from": ..., "message": ...}` object on each line.

The key words "must" and "must not" are requirements. This is protocol version `1`.

Optional fields and message types may be added to what the engine sends without changing the
version. A bot must send only the fields and messages that this version defines. A new field for
bots needs a new version, or an offer in `hello`.

## Lines

The engine starts the bot as a program. It writes to the bot's standard input and reads the bot's
standard output.

- Each message is one JSON object on one line, in UTF-8 without a byte order mark, ending in `\n`.
  `\r\n` is accepted.
- A line from the engine has at most 1,048,576 bytes, including its ending.
- A line from a bot has at most 65,536 bytes, including its ending. It has at most 10,000 values,
  which the engine checks by counting the characters `,`, `[` and `{`, including those inside
  strings. A competition that sets other limits must tell the authors of the bots.
- `type` names the message. `kind` names an action or an event.
- Times are in milliseconds, in fields that end in `_ms`.
- Standard error is for the bot's own logs. The engine never reads it as messages.

The engine is strict with what a bot sends. Besides JSON's own rules, a line from a bot must not
have:

- a field that this document does not list, or a value of the wrong type (`"3"` is not a number);
- the same key twice in one object;
- an integer outside -9007199254740991 to 9007199254740991, or a number too large for a double;
- half of a surrogate pair, such as `"\ud800"`;
- lists and objects nested more than 32 deep, counting the message itself;
- a key that starts with `$` anywhere in `action`. Such keys are reserved.

### Limits for games

What a game puts into a message must fit in it: its settings, observations, legal actions and event
payloads. The engine refuses to write a message that has:

- more than 1,048,576 bytes on its line. Characters outside ASCII are written as escapes such as
  `\u00e9`, which are longer;
- an integer outside -9007199254740991 to 9007199254740991, `NaN` or an infinite number;
- half of a surrogate pair.

A list of `options` or `items` has at most 1,000 values.

## A match

```text
engine                              bot
  | ---- hello ---------------------> |
  | <--------------------- ready ---- |   within clock.handshake_ms
  |                                   |
  | ---- event ---------------------> |   zero or more
  | ---- act, id 1 -----------------> |
  | <-------------- action, id 1 ---- |   within time_ms, then bank_ms
  |      ...                          |
  | ---- end -----------------------> |
  | ---- closes the bot's input ----> |
  |                                   |   the bot exits
```

The bot runs for the whole match, so it can load a model once and remember what it has seen. It must
write only in answer to `hello` and `act`, except that it may send an `error` without an `id` at any
time. If its input closes, the match is over for it and it must exit, even if no `end` came.

## Messages from the engine

### `hello`

| Field | Type | Meaning |
|---|---|---|
| `protocol` | integer | The protocol version. A bot that does not know it answers with `error`. |
| `match_id` | string | The match's identifier. |
| `game` | object | `name` and `version`, which are strings, and `rules_version`, an integer that goes up when the rules change. `version` is the version of the game's code, as the organiser gives it. |
| `seat` | integer | This bot's player number, from 0. |
| `players` | integer | The number of players. |
| `seed` | string | This bot's own seed: 64 lower-case hexadecimal digits. |
| `config` | object | The game's settings. |
| `clock` | object | The time limits. See [Time](#time). |
| `observation` | string | `complete` or `recent`. |
| `paused` | boolean, optional | Whether the bot is stopped while it is not being asked. See [Time](#time). |
| `max_steps` | integer, optional | Play stops after this many steps, and the position is scored as it stands. |
| `higher_score_wins` | boolean, optional | Whether a higher score is better. |

```json
{"type":"hello","protocol":1,"match_id":"example-1","game":{"name":"high_bid","version":"0.1.0","rules_version":1},"seat":0,"players":2,"seed":"8c1f0e6b5d2a49733b90c4de17fa8265049be3d1c7a65f2810d4b39e6c7f5a12","config":{"rounds":3},"clock":{"mode":"wall_clock","handshake_ms":5000,"per_move_ms":200,"bank_ms":2000},"observation":"recent"}
```

A bot that takes its random choices from `seed` is easier to debug, because it plays the same way
again. The seed says nothing about the game's hidden information or the other bots' seeds.

`observation` says whether the bot is told what happens in the game. The organiser chooses it, and
`recent` is usual. In both cases every `act` holds what the player needs in order to act.

- `complete`: the engine sends none of the game's events.
- `recent`: the engine also sends an `event` message after each step in which something happened that
  the player may know.

Notices from the engine, whose kinds start with `ergodiac.`, are sent as `event` messages in both
cases. The bot must remember what it needs from them.

### `act`

| Field | Type | Meaning |
|---|---|---|
| `id` | integer | The request's number. It goes up with each request to this bot. It counts only this bot's requests, so it says nothing about the other players. |
| `step` | integer | The step of the match, from 0. |
| `phase` | string | The game's name for this part of the turn. |
| `observation` | object | What the player sees. The game documents it. |
| `legal` | list | The actions that are legal now. It is never empty. |
| `default` | object, optional | A legal action that the game takes as a safe choice. It is left out if the game names none. |
| `time_ms` | integer | The allowance for this move. |
| `bank_ms` | integer | What is left in the bank, rounded down. |

```json
{"type":"act","id":1,"step":0,"phase":"bid","observation":{"round":1,"hand":[3,7,9],"coins":5},"legal":[{"kind":"pass"},{"kind":"bid","fields":{"amount":{"min":1,"max":5},"card":{"options":[3,7,9]}}}],"default":{"kind":"pass"},"time_ms":200,"bank_ms":2000}
```

A bot can send `default` back as its answer when it has nothing better. When a bot fails, most games
use the same action in place of the bot's own. A game with its own rule for failures may do otherwise.

Each entry of `legal` has a `kind`, and allows an action with that `kind` and exactly the entry's
`fields`. An entry without `fields` allows only the `kind`. One `kind` can have several entries, and
the action must match one of them. Each field has one of these rules:

| Rule | The value is |
|---|---|
| `{"min": 0, "max": 9}` | An integer in the range. With `step`, it is `min` plus a multiple of `step`. |
| `{"min": 0, "max": 1.5, "integer": false}` | Any number in the range. With `"places": 2`, it has at most [2 decimals](#decimals). |
| `{"options": [...]}` | One of the listed values, which can be any JSON. |
| `{"items": [...], "max_items": 3}` | A list of listed values, with `min_items` (0 if absent) to `max_items` items. An item appears once at most, unless `"repeats": true`. |
| `{"max_items": 5, "each": {...}}` | A [list of objects](#lists-of-objects), with `min_items` (0 if absent) to `max_items` of them. |

A part that is left out has its usual value: `step` is 1, `integer` is true, `min_items` is 0, and
`repeats` and `free` are false. The engine may also write these.

An entry with `"free": true` allows any fields. The game documents what it accepts.

An integer must be written as one: `5`, not `5.0`.

#### Decimals

With `places`, the value is a number in the range with at most that many digits after the decimal point.
`41`, `41.2` and `41.25` have at most 2 decimals, and `41.255` has more.

- The engine reads the number as a double, like most languages. The value is legal if it is the double
  nearest to a decimal number with at most `places` decimals. So `0.07` and `41.1` are legal, although no
  double is exactly equal to them. `0.1 + 0.2` is not `0.3` in most languages, and is not legal: round it
  first.
- A safe way to make a value is to choose a whole number of the smallest unit, such as cents, and to
  divide it by 10 to the power of `places` as the last step.
- `places` is from 1 to 15, and comes only with `"integer": false`. `min` and `max` are themselves legal
  values. In units of the last decimal, both are within 2^53 - 1 of zero.

#### Lists of objects

`each` has a rule for each field of an object. The value is a list, and every item in it must be an
object with exactly those fields, in any order. Equal items are allowed. An item can hold numbers and
listed values, but no list with rules of its own: `each` never holds `items` or another `each`.

```json
{"type":"act","id":4,"step":3,"phase":"trade","observation":{"price":40.5},"legal":[{"kind":"trade","fields":{"orders":{"max_items":5,"each":{"side":{"options":["buy","sell"]},"quantity":{"min":1,"max":10},"limit":{"min":-10000,"max":10000,"integer":false,"places":2}}}}}],"default":{"kind":"trade","orders":[]},"time_ms":200,"bank_ms":2000}
```

```json
{"type":"action","id":4,"action":{"kind":"trade","orders":[{"side":"buy","quantity":3,"limit":41.25}]}}
```

The reason for a refusal names the item, counted from 1: `orders item 1: limit has more than 2 decimals`.
A list must also fit in one [line](#lines), whatever `max_items` says.

A bot must ignore an entry that it does not understand, such as one with an unknown kind of rule,
and choose another. A new kind of rule is announced by a new `protocol` number.

### `event`

| Field | Type | Meaning |
|---|---|---|
| `events` | list | What happened, in order. Each has a `kind` (string) and a `payload` (object). |

```json
{"type":"event","events":[{"kind":"revealed","payload":{"bids":[2,1],"winner":0}}]}
```

The bot must not answer. The game documents its kinds. Where a payload holds something that this
player may not see, it has `{"$redacted": true}` in its place.

Events are sent when the step is over, also to a player who is not asked next or who is out of the
game. The last ones come just before `end`. Several `event` messages can follow each other.

Kinds that start with `ergodiac.` come from the engine:

| Kind | Payload |
|---|---|
| `ergodiac.invalid` | The engine used something other than the bot's reply. `request_id`: the request. `code`: the [failure](#failures), such as `timeout` or `invalid`. `reason`: an explanation of it, built only from `legal` and what the bot itself did. `applied`: the action used instead, or `null`. |

`ergodiac.invalid` is sent whenever the engine used something other than the bot's reply, including
after a timeout, and whether `observation` is `complete` or `recent`.

### `end`

| Field | Type | Meaning |
|---|---|---|
| `score` | number | This player's score. The game says whether higher or lower is better. |
| `rank` | integer or null | This player's rank, where 1 is best. `null` if the game gives no ranks. |
| `reason` | string | Why the match ended. |
| `forfeited` | boolean | Whether this player forfeited. |

```json
{"type":"end","score":2.0,"rank":1,"reason":"rounds_played","forfeited":false}
```

The bot must exit without answering. The engine stops a bot that is still running after 1,000 ms.
That is not a failure.

A player who is out of the game early gets `end` only when the match ends. Until then its bot waits.
It gets no more requests, but it still gets events.

A match that is called off has no scores, so no `end` is sent. The bot's input closes.

## Messages from the bot

The text in `name`, `sdk` and `message` is untrusted. Whoever logs or shows it must escape control
characters, which could otherwise change what a terminal displays.

### `ready`

| Field | Type | Meaning |
|---|---|---|
| `name` | string or null, optional | A name for logs, up to 64 characters. |
| `sdk` | string or null, optional | The library that the bot uses, up to 64 characters. |

`null` means the same as leaving the field out: not given.

Before `ready`, the engine ignores every line that is not `ready` or `error`, such as the greeting of
a library. They count towards the [limit on lines](#failures).

```json
{"type":"ready","name":"careful","sdk":"python/0.1.0"}
```

### `action`

| Field | Type | Meaning |
|---|---|---|
| `id` | integer | The `id` of the `act` that this answers. |
| `action` | object | The action, with a `kind` (string) and the fields that `legal` lists for it. |

```json
{"type":"action","id":1,"action":{"kind":"bid","amount":2,"card":7}}
```

### `error`

| Field | Type | Meaning |
|---|---|---|
| `id` | integer or null, optional | The `id` of the `act` that the bot has no action for. `null` means the same as leaving it out. |
| `message` | string | What went wrong, up to 1,000 characters. |

There are two kinds of failure:

- **With `id`:** the bot's code failed on this request. The bot plays no move for it, but goes on. This
  answers the request as an `action` does, and costs one `error` [failure](#failures).
- **Without `id`:** the bot cannot go on. The engine treats it as a crash, and stops the bot. Before
  `ready`, every `error` means this.

```json
{"type":"error","id":7,"message":"IndexError: list index out of range"}
```

```json
{"type":"error","message":"this bot speaks protocol 1 only"}
```

So a bot that catches its own mistakes usually loses one move, and not the match. The start of `message`
is kept in the replay, which others may read. Longer explanations belong in the log.

## Time

`clock` has these fields:

| Field | Meaning |
|---|---|
| `mode` | `wall_clock`: time that passes. `cpu_time`: time that the bot's processes spend computing. `wall_clock` if absent. |
| `handshake_ms` | The time to start and send `ready`. |
| `per_move_ms` | The allowance for each move. |
| `bank_ms` | Extra time for the whole match. |

A move uses its own allowance first, and unused allowance is lost. Any time over it comes out of the
bank, which is never refilled. A move is late when both are used up.

With 200 ms for each move and 2,000 ms in the bank, a move that takes 350 ms leaves 1,850 ms.

- The handshake starts just before the engine starts the program.
- A move starts just before the engine begins to write the messages of the step. It is the same
  moment for every bot that is asked in the step.
- Both end when the engine has read the `\n` of the bot's line.

So the time includes the delivery of the messages. Leave a margin. A bot that is still busy with an
earlier request loses that time as well.

A bot is paused while it is not being asked: from its answer, or from the end of its time, until its next
request. So it cannot think while the others play, and it must finish its work before it answers. What it
leaves for later is done in the time of its next request. A game can allow bots to think all the time.
`paused` in `hello` says which holds in this match.

## Simultaneous moves

Several players can have a request in the same `step`. The engine then starts their clocks at the same
moment, and does not wait for one bot before it writes to the next. It shows no reply to anyone until
each one is in or late. Answering first gives no advantage and reveals nothing.

## Failures

| Failure | Cause |
|---|---|
| `timeout` | No `ready` in time, or no action in time. |
| `invalid` | The action is not one that `legal` allows. |
| `error` | The bot sent `error` with the `id` of the request. It goes on. |
| `protocol` | The bot sent a line that is not a valid message, or a message that was not asked for. |
| `crash` | The program exited during the match, or sent `error` without an `id`. |
| `limit_exceeded` | The bot used more memory or another resource than it was allowed, or wrote too much. |

- If a bot is not `ready` in time, or exits before that, the match is called off and the failure counts
  against that bot.
- There is no second chance after an illegal reply, even if time is left.
- An answer is an `action`, or an `error` with an `id`. One with the `id` of an earlier request to this
  bot is dropped, and is not a failure. It is a late answer, or a second answer to a request that has
  been answered. An answer that arrives before its request was sent is accepted.
- A bad line is one that is not a valid message, or a message that was not asked for. It makes the
  request a `protocol` failure, and the engine does not use the bot's answer.
- **The answer ends the request, and the bad line does not.** After a bad line the engine still waits
  for the answer or the end of the time. However many bad lines come before the answer, the request
  fails once.
- A bad line that comes when the bot is not being asked counts for its next request.
- A bot may write 101 lines more than the requests that it has had. After that it is stopped, with
  `limit_exceeded`. Dropped and ignored lines count.
- After a `protocol` failure the match goes on for that bot, unless the game or the competition
  removes it.
- The game's own rules decide the consequence, such as a default action or a forfeit. If they do not
  say, the competition's settings decide. [The rules for a match](../match/README.md) give the usual
  ones, and say which timeouts count.

A bad line has one of these codes, with a reason that the bot's author can be shown:

| Code | The line |
|---|---|
| `too_long` | has too many bytes or too many values. |
| `not_utf8` | is not UTF-8. |
| `not_json` | is not one JSON value. |
| `duplicate_key` | has an object with the same key twice. |
| `bad_number` | has a number that is out of range, `NaN` or `Infinity`. |
| `bad_text` | has half of a surrogate pair. |
| `too_deep` | is nested too deeply. |
| `not_a_message` | is JSON, but not a message from this document. |
| `not_asked_for` | is a message from this document that the engine did not ask for. |

If several apply, the engine reports any one of them.

## What a bot must ignore

A newer engine may send more than this document lists. A bot must ignore, without failing:

- a field that it does not know, at any level;
- a message with a `type` that it does not know;
- an event with a `kind` that it does not know;
- an entry of `legal` that it does not understand. It chooses another.

A bot must also accept new values in strings such as `phase` and `reason`.

## Protect standard input and output

Every line on standard output is read as a message, so after `ready` one forgotten debugging `print` is
a `protocol` failure. Every line on standard input is a message for the bot, so whatever else reads from
it, such as `input()`, a debugger or a program that the bot starts, takes a message away. The bot then
waits for a request that has gone, and is late.

- Write logs to standard error.
- At the start, keep a private handle to standard output for messages, and point the usual one at
  standard error. Then `print`, and libraries that write by themselves, do no harm.
- Do the same with standard input: keep a private handle for messages, and point the usual one at an
  empty input, such as `/dev/null`, or `NUL` on Windows. Then a forgotten `input()` fails at once, where
  you can see it.
- Do this for the process, with `dup2` or its like, and not only for the names in your language. A program
  that the bot starts gets the handles of the process. It must not get the private ones.
- Flush after every message. Many languages hold back output that goes to a pipe, and the engine
  then sees no reply and reports a `timeout`.
- Read one line at a time. A loop that waits for the end of the input before it starts never answers.
