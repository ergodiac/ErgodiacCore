# Seeds and random numbers

This is the rule for every implementation, in any language. Two implementations that follow it give
the same values, bit for bit. `vectors.json` holds expected values from an independent
implementation (see [Test vectors](#test-vectors)).

The key words "must" and "must not" are requirements.

## Names

A replay names the algorithm as `chacha12`, version `1`. Any change that alters a value produced
below needs a new version. Reading a replay with an unknown algorithm or version is allowed, but
re-running it must be refused.

## Seeds

Each match has one **master seed**: 32 bytes from the operating system's secure random source. It
reveals every hidden card, so it is secret until the match ends.

Every other seed is derived from it with one function:

```text
derive(key, label) = HMAC-SHA-256(key, UTF-8 bytes of label)      (32 bytes)
```

The key is the 32 raw bytes, not their hexadecimal text. The `1` in each label is the algorithm
version.

| Seed | Derivation | Who receives it |
|---|---|---|
| Game seed | `derive(master, "ergodiac/1/game")` | The game |
| Bot seed for a seat | `derive(master, "ergodiac/1/bot/" + seat)` | That bot only |
| Stream key | `derive(game seed, "ergodiac/1/stream/" + name)` | Nobody: computed inside the game's process |

- `seat` is the player's number in decimal, from `0`, with no leading zeros. It is below 2^32.
- A stream name matches `[a-z0-9_.]{1,64}`.
- Seeds are written as 64 lower-case hexadecimal digits. A reader must refuse any other form.

HMAC works in one direction. A bot cannot get from its own seed to the master seed, the game seed or
another bot's seed. A game cannot reach a bot's seed.

## Streams

A game draws from named streams, such as `deck` or `dice`. Each stream is independent, so adding a
draw to one does not change the values of another. Asking for the same name again continues the
stream; it does not start again.

A stream is the ChaCha keystream with **12 rounds**. The state is sixteen 32-bit words, set out as in
the original ChaCha design:

| Words | Value |
|---|---|
| 0 to 3 | `0x61707865`, `0x3320646e`, `0x79622d32`, `0x6b206574` |
| 4 to 11 | The stream key, as little-endian words |
| 12 and 13 | The block number, a 64-bit integer from 0, low word first |
| 14 and 15 | Zero |

The block function is the one in RFC 8439, section 2.3, with 6 double rounds in place of 10. RFC 8439
gives the block number one word and the nonce three. That is the only other difference.

Read the output words in order, and join them in pairs with the low word first. Each pair is one
**draw**: an unsigned 64-bit integer. Every operation below uses whole draws, in order.

## Operations

`below(n)` is a building block and is not public. It gives an integer from 0 to n - 1, each equally
likely, for `1 <= n <= 2^53`:

```text
limit = 2^64 - (2^64 mod n)
repeat: x = next draw
until x < limit
return x mod n
```

`limit` is 2^64 when `n` is a power of two, which does not fit in an unsigned 64-bit integer.

It always uses at least one draw, even when `n` is 1.

| Operation | Result |
|---|---|
| `random()` | `(next draw >> 11) * 2^-53`, a number from 0 up to but not including 1 |
| `randint(a, b)` | `a + below(b - a + 1)`. Both ends are included |
| `choice(items)` | `items[below(length)]` |
| `shuffle(items)` | For `i` from `length - 1` down to 1: swap `items[i]` and `items[below(i + 1)]` |
| `sample(items, k)` | On a copy, for `i` from 0 to `k - 1`: swap items `i` and `i + below(length - i)`. Return the first `k` |

- In `randint`, `a` and `b` must be from `-(2^53 - 1)` to `2^53 - 1`, `a <= b`, and
  `b - a + 1 <= 2^53`. Every JSON reader can then hold the result exactly.
- `choice` needs at least one item. `sample` needs `0 <= k <= length`. `shuffle` and `sample` accept
  an empty list, and then use no draws.
- A list has at most 2^53 - 1 items.
- Wrong arguments are an error. They use no draws and add nothing to the record.

## The record of draws

Each operation adds one entry to the match's record, in the order the game made the calls. Replays
store it. An entry has the `stream` name, `op`, `args` and `value`. It holds positions, not the items
themselves, so that it is always plain numbers. A number from `random` must be read as the nearest
64-bit floating-point number, which some fast JSON readers do only as an option.

| `op` | `args` | `value` |
|---|---|---|
| `random` | `[]` | The number |
| `randint` | `[a, b]` | The integer |
| `choice` | `[length]` | The position chosen |
| `shuffle` | `[length]` | For each new position, the old position of the item now there |
| `sample` | `[length, k]` | The positions chosen, in order |

## Test vectors

The `operations` of each match start at the first draw of its stream.

`rejection` is a case where the first draw is at or above the limit, so an implementation that forgets
to draw again fails it.

`vectors.json` was written by a separate Rust program that uses the published crates `rand_chacha`,
`hmac` and `sha2`. It shares no code with this project. The first block of
`keystream_zero_key` also matches the ChaCha12 values in `draft-strombergson-chacha-test-vectors-01`,
and `chacha20_rfc8439_block` is the example in RFC 8439, section 2.3.2.
