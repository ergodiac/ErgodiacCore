# Replays

A replay is a file that records one match. This is the rule for every program that reads or writes
one, in any language. [hidden-values.md](hidden-values.md) is the rule for hidden values in the
state. [example.jsonl](example.jsonl) is a small complete replay.
[replay-record.json](../../protocol/schemas/replay-record.json) is the JSON Schema of one record.

The key words "must", "must not" and "may" are requirements.

## The file

A replay is JSON Lines: UTF-8 text with one JSON object on each line. Every line, including the
last, ends with `\n`. A finished file may be compressed with gzip. Readers must recognise gzip by its
first two bytes, `1f 8b`.

Every number must be finite: `NaN`, `Infinity` and a number that is too large, such as `1e999`, are
not allowed. Integers must be within **9,007,199,254,740,991** (2^53 - 1) of zero, because many
languages change larger ones. Text must not hold half of a surrogate pair.

A writer must keep to these limits, so that every reader can open the file:

| Limit | Value |
|---|---|
| A line, with its ending | 4,194,304 bytes (4 MiB) |
| A file, before compression | 134,217,728 bytes (128 MiB) |
| The bytes `,`, `[` and `{` in a line, counted together, also inside text | 200,000 |
| The same bytes in the whole file | 10,000,000 |

The last two limit the memory that a file needs. A writer should stop adding steps while there is
still room for the `result`, `seeds` and `footer`. A program may let its user choose other limits for
the line and the file.

Each object is a **record**, and its `type` names it. The order is:

| Record | How many |
|---|---|
| `header` | One |
| `step` | Any number. `step` counts from 0 with no gaps, and step 0 is the state after the deal |
| `result` | One |
| `seeds` | One or none |
| `footer` | One |

The file is written while the match runs, and a bot might manage to read it. **A writer must not
write a seed anywhere before the `result` record.**

## Reading

- Ignore fields and record types that you do not know. A newer version may have added them.
- Refuse a file whose `format`, `format_version` or `frame_encoding` you do not know. Look at these
  first: in another version, the other fields may be different.
- Accept unknown values wherever a table below says "known values", and show them as text.
- Ignore a last line that has no `\n`: it is half written.
- Never trust a size or a count in the file. Refuse a file that is over the limits, and count before
  you parse. For a compressed file, limit the bytes on both sides: a small file can hold a very large
  one, and a large file can hold nothing.

A file is then one of these:

| Verdict | Meaning |
|---|---|
| Complete | The footer is the last line, and it is right |
| Incomplete | There is no footer. The match is still running, or the file was cut off. The records can be shown |
| Damaged | A line is not a valid record, does not fit the header, or is in the wrong order; the footer is wrong; something follows it; or it was read but the compressed data around it is damaged or cut off. The records before the damage can be shown with a warning |

The hash finds accidents. It does not prove who wrote the file.

## Records

"Optional" fields may be missing. All others are always present, even if they are `null`. Hashes are
SHA-256, as 64 lower-case hexadecimal digits. A seat is a player's number, from 0, and must be in the
match.

Hidden markers may appear only in `state` and in the `payload` of events. `config`, `supervisor`,
`action`, `legal` and `detail` are never masked, so none of their keys, at any depth, may start with
`$`.

### `header`

| Field | Value |
|---|---|
| `format`, `format_version` | `"ergodiac-replay"` and `1` |
| `match_id` | Text |
| `created_at` | When the match started: RFC 3339, in UTC, ending in `Z` |
| `engine_version`, `protocol` | The version of Ergodiac (text) and of the bot protocol (an integer) |
| `game` | `name`, `version`, `rules_version`, and optional `package_hash` |
| `config` | The game's settings: an object |
| `players` | For each seat in order: the bot's `name` and `version_hash` |
| `clock` | `mode` (known values: `wall_clock`, `cpu_time`), `handshake_ms`, `per_move_ms`, `bank_ms` |
| `random` | `algorithm` and `algorithm_version`, as in [the random numbers rule](../random/README.md). Never a seed |
| `audience` | `kind` (known values: `organiser`, `spectator`, `player`), and `seat` for a player only |
| `revealed` | `true` if a published copy shows the hidden values |
| `derived_from` | Optional. For a published copy, the `sha256` of the organiser's copy |
| `frame_encoding` | `"full"`: every step holds the whole state |
| `ranked` | Whether the match counts for a ranking |
| `parallel_matches`, `pinned` | Optional. How many matches shared the machine, and whether each bot had its own cores |
| `supervisor` | Optional. How the bots were run: an object. It is published, so it must hold nothing private |

### `step`

| Field | Value |
|---|---|
| `step` | The number of the step |
| `actions` | What players did since the last step. See below |
| `events` | What happened, in order: `kind`, `payload`, and `visible_to`, which lists the seats that saw it, or is `null` if everybody did |
| `draws` | The random draws, in order: `stream`, `op`, `args`, `value`. Empty in a published copy |
| `state` | The whole state, with markers around hidden values |
| `requests` | Who must act next: `request_id`, `seat`, `phase`, optional `legal`, and optional `observation`, which is what the bot was sent |
| `over` | Whether the game has ended |
| `debug` | Optional. The game's messages to the organiser: any JSON |

An action has `seat`, `request_id`, `status`, `action`, and optional `code`, `reason`, `wall_ns` and
`cpu_ns`. The known values of `status` are `ok`, `timeout`, `invalid`, `crash`, `protocol`,
`limit_exceeded` and `forfeit`. `action` is the action that the game applied, which may be a
replacement for a bad one. It is `null` if there was none, or if this copy withholds it.

`legal` lists the actions that the player may choose. Each entry has a `kind`, the `fields` that go
with it and what each may hold, and `free`, which is `true` if any fields are allowed.
[The bot protocol](../protocol/README.md) describes them.

`observation` is normally left out, because it is much larger than everything else.

### `result`

| Field | Value |
|---|---|
| `status` | Known values: `completed`, `void` |
| `outcome` | `null`, or what the game reported: `scores` with one for each seat in order, `ranks` or `null`, `reason`, `forfeits` and `detail`. All of it is public |
| `faults` | What went wrong: `seat` (`null` if no bot caused it), `code`, and optional `step` |
| `notes` | Messages for the organiser: a list of text |

### `seeds`

`master_seed` is the match's master seed. It reveals every hidden value.

### `footer`

`records` is the number of lines before the footer. `sha256` is the hash of every byte before the
footer's line, including the last `\n`. Both cover records of unknown types.

## Published copies

The organiser keeps the full copy. A copy for a spectator or a player must be made from it as
follows, before it leaves the server. "Revealed" is the organiser's choice, and a match must not be
revealed while it runs.

| Part | Not revealed | Revealed |
|---|---|---|
| `state`, and `payload` of events | Masked for the viewer | Revealed |
| Events whose `visible_to` does not list the viewer | Dropped | Kept |
| `visible_to` of a private event | Only the viewer's seat | Kept |
| `action` of other players | `null` | Kept |
| `reason` of other players | Dropped | Kept |
| `legal` of other players' requests | Dropped | Kept |
| `notes` | Emptied | Kept |
| `seeds` | Dropped | Kept only if the organiser asks |
| `draws`, `debug`, `observation`, `wall_ns`, `cpu_ns` | Dropped | Dropped |

The header names the `audience` and says whether the copy is `revealed`. `derived_from` is set only
if the organiser's copy holds a seed. Without one, a viewer might guess the hidden values and use
the hash to confirm the guess.

Everything else is public, including who was asked to act, in which `phase`, and the `status` and
`code` of every action. A game must not let those give a secret away.

The actions of other players are left out of a copy that is not revealed, even if everybody saw them.
A game must therefore also send each public bet or move as an event whose `visible_to` is `null`.
Otherwise nobody who watches such a copy can see it.

A published copy has its own footer, and must not hold a hidden marker anywhere, or anything that the
table drops. A reader must treat a published copy with a hidden marker, `draws`, `debug` or
`observation`, or with `seeds` when it is not revealed, as damaged. A match without a `result` must
not be revealed.

## Watching and re-running

Any replay can be watched, because every step holds the whole state. Running a match again and
getting exactly the same steps is promised only if the seed is known, the random algorithm and its
version are known, and the game has the same `rules_version`. If `rules_version` is the same but
`package_hash` is not, the rules may have changed without a new version, so a program should warn.
