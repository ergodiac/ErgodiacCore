# The ladder

A ladder lets many bots play again and again, and ranks them. These are its rules, for every
implementation. Two implementations that follow this page give the same tables of players and the
same leaderboard, bit for bit.

## 1. Words

- An **entry** is one place on the leaderboard. It has a name, an author and versions of a bot, of
  which the last one is **current** and the others are **old**. An author may have several entries.
- A **version** is known by the hash of its files and command. Whoever goes back to an earlier version
  has it as the current one again, with its results.
- A **game** is one match, as in [the match](../match/README.md). It gives one result.
- A **table** is the players of one game. All tables of a ladder have the same number of players,
  `n`, which is at least 2.
- A **block** is `n` games at one table, in which every player has every seat once.
- In a **round**, every table plays one block.

## 2. Settings

| Setting | Default | Meaning |
|---|---|---|
| `old_games` | 40 | The old versions of an entry weigh at most as much as so many games (4.2). At least 1 |
| `provisional` | 80 | With fewer games, a place is provisional |
| `failed_in_a_row` | 3 | So many failed starts in a row pause a bot (7.1) |
| `failed` and `failed_of` | 5 and 20 | So many failed starts among the last so many games do as well |
| `repeats` | 2 | How often a game is played again after a fault of the computer (6.3) |

## 3. Points for one game

3.1 The **rank** of a player is one more than the number of players who did better. The game reports
the ranks. If it does not, they follow from the scores.

3.2 The player with rank `r` gets `n - r` points: 3, 2, 1 and 0 at a table of four. Players who
share a rank share the points of the places that they fill, in equal parts. If `k` players have the
rank `r`, each gets `n - r - (k - 1) / 2`.

| Ranks | Points |
|---|---|
| 1, 2, 3, 4 | 3, 2, 1, 0 |
| 1, 2, 2, 4 | 3, 1.5, 1.5, 0 |
| 1, 2, 3, 3 | 3, 2, 0.5, 0.5 |
| 1, 1, 1, 1 | 1.5, 1.5, 1.5, 1.5 |

3.3 What counts:

| How the game ended | Who gets a result |
|---|---|
| It is `completed` | Every player, by 3.2, also those who forfeited |
| It is `void` because one or more bots did not start, with no host or game fault | Each player whose bot did not start gets 0 points. The others get no result |
| It is `void` for any other reason | Nobody |

A bot that did not start has a fault with a seat and no `step`. A fault with a seat and a step,
including step 0, happened during play.

3.4 The organiser may **strike out** a game, for example if somebody has tampered with the computer
that played it. Then nobody has a result from it, and it does not count for 7.1. The block goes on as
if it had not been struck, and the game is not played again. Its players now have fewer results, so
6.1 prefers them from the next round on. A pause that it caused stays until 7.2 ends it.

## 4. The rating

4.1 The rating of an entry is its average number of points, over all of its results.

4.2 Results of old versions still count, but a new version must be able to move the rating. If the
old versions have more than `old_games` results together, each of these weighs
`old_games / (number of old results)`. All other results weigh 1.

4.3 With the weight `w` and the points `p` of each result, the rating is `sum(w × p) / sum(w)`. An
entry without results has no rating.

4.4 **The range** says how much luck may be in the rating. The games of one block are alike, as the
same bots meet, so a block and not a game is the unit. For each block `b` in which the entry has a
result, `W` is the sum of its weights and `P` the sum of its weighted points. With `B` such blocks:

```text
D(b)  = P(b) - rating × W(b)
error = sqrt(B / (B - 1) × sum of D(b)²) / sum of W(b)
low   = max(0, rating - 1.96 × error)
high  = min(n - 1, rating + 1.96 × error)
```

With one block there is no range: `low` is 0 and `high` is `n - 1`.

4.5 *Example.* Tables of four, and `old_games` is 2. The old version played one block and got 0, 1,
0 and 1 points. The new one played one block and got 3, 2, 3 and 1.

- There are 4 old results, so each weighs 2 / 4 = 0.5.
- Old block: `W` = 2 and `P` = 1. New block: `W` = 4 and `P` = 9.
- The rating is (1 + 9) / (2 + 4) = 1.6667.
- `D` is 1 - 1.6667 × 2 = -2.3333, and 9 - 1.6667 × 4 = 2.3333.
- The error is sqrt(2 / 1 × (5.4444 + 5.4444)) / 6 = 0.7778, and 1.96 × 0.7778 = 1.5244.
- The range is from 0.1422 to 3, because 3.1911 is more than any bot can reach.

4.6 **The same bits.** All numbers are 64-bit floating-point numbers. Within an entry, the blocks are
taken in the order of their numbers, and the games of a block in the order in which they were
played. Each sum starts at 0 and adds one value after another, without any correction of
rounding.

The rating is calculated from the points without their weights, whose sums are exact. Let `O` be the
sum of the points of the `o` old results, and `N` that of the `c` results of the current version. If
`o` is more than `old_games`, the rating is `(old_games × O / o + N) / (old_games + c)`, and
otherwise `(O + N) / (o + c)`, from left to right. So a rating is never more than `n - 1`, and two
entries that always get the same points have equal ratings, whatever their weights are.

For the error, `P(b)` and `W(b)` are summed first, with the weights, and then the `W(b)`. The sum of
the squares is multiplied by `B`, then divided by `B - 1`, and then the root is taken.

## 5. The leaderboard

5.1 It has every entry with a result, also a paused one, but no entry that has left the ladder. The
highest rating comes first. Entries with equal ratings are ordered by name, by the numbers of the
characters.

5.2 The **place** is one more than the number of entries with a higher rating.

5.3 Luck may have decided between two entries whose ranges overlap. So each line also shows the best
and the worst place that the ranges allow:

- `best` is one more than the number of entries whose `low` is higher than this entry's `high`.
- `worst` is the number of entries, this one included, whose `high` is not lower than this entry's
  `low`.

5.4 It also shows the number of results, the number of those of the current version, whether the
place is provisional, and whether the entry is paused.

## 6. A round

6.1 **Who plays.** All entries that are neither paused nor gone are active. With `A` active entries,
the number of tables `T` is the largest one for which `T × n` players can be found with at most `T`
entries of one author. If that is 0, no round can be played.

1. Take the active entries in the order of their names, and shuffle them.
2. Order them by the number of results so far, the fewest first. Equal ones keep their order.
3. Go through them and take each one, unless its author already has `T` entries among those taken,
   until there are `T × n`. The others sit out.

6.2 **Who meets whom.** Two entries of one author never meet.

1. Take the chosen entries in the order of step 1 of 6.1. Then order them by the number of chosen
   entries that their author has, the most first, and keep the entries of one author together: the
   author whose first entry comes earliest goes first.
2. The entry with the number `i`, from 0, goes to table `i mod T`.
3. Shuffle each table. Its order gives the seats of the first game. In each further game of the
   block, everybody moves on by one seat: the player at position `p` has the seat `(p + g) mod n` in
   the game with the number `g`, from 0.

The shuffles are those of [the random numbers](../random/README.md), with the game seed of the
ladder's own master seed and the stream `round.` and the number of the round, from 1. The order of
the draws is: the entries, and then the tables by their numbers.

6.3 **When a game has no result.**

- After a fault of the computer (`host_fault`), the game is played again with a new seed, at most
  `repeats` times. After that it is left out, and the block goes on. This also applies if a bot
  did not start.
- After a fault of the game (`game_error`), it is left out, and the block goes on. Nobody is blamed.
  This also applies if a bot did not start.
- If a bot does not start and there is no host or game fault, the rest of its block is not played.

6.4 Every game has a new, secret master seed. A ladder never uses one twice.

## 7. Pausing

7.1 A bot gets a failed start only if it gets 0 points for failing to start under 3.3. A current
version is paused if its last `failed_in_a_row` results are all failed starts, or if at least
`failed` of its last `failed_of` results are.

7.2 A paused entry plays again when it gets a new version, or when the organiser says so. After that,
only results that come later count for 7.1.

7.3 A pause takes nothing away. Its results still count, and it stays on the leaderboard.

## 8. Test vectors

`vectors.json` holds expected values. Every version must give the same ones, and the tests of each
version read this file. The Python version wrote it from ladders made at random. The Rust version was
written from these rules alone, by somebody who had not seen the Python version, and gives the same
values. If the two ever differ, the rules decide and not the file.

| Part | What it holds |
|---|---|
| `ladders` | Entries and games, with the leaderboard and the tables of one round. `rating`, `low` and `high` are the 16 hexadecimal digits of the 64 bits of the number. Each byte of the master seed is `seed_byte` |
| `blocks` | How each game of a block ended, and the numbers of the games that were played |
| `pauses` | For the results of one version, the oldest first, whether the bot did not start (`1`), and whether it is paused |

A game has one of these endings:

| Ending | Meaning |
|---|---|
| `ranks`, or `scores` with `higher_score_wins` | It is completed |
| `did_not_start` | The bots in these seats did not start. If a host or game fault is also listed, it takes precedence by 6.3 |
| `game_error`, `host_fault` | Only the game or only the computer failed |
