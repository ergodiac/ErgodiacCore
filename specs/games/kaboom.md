# Kaboom

The rules of Kaboom as a game for bots, version 1. The code is in `packages/games-kaboom`. If the
code and this page differ, one of them is wrong.

**In short.** Finish with the lowest total in your hand. Your cards lie face down, and you have seen
only one of them. On your turn you draw a card, and either throw it on the pile or put it in place
of one of your cards. After that, everybody may try to pair: name any face-down card that you think
has the same rank as the card on the pile. A right guess gets rid of a card, and a wrong one costs a
penalty card. Some cards let you look at cards or swap them. If you think that you have the lowest
hand, call "Kaboom", and everybody else gets one more turn.

## 1. Cards and table

1.1 The deck is one or more packs of 54 cards: 52 cards and 2 jokers each.

1.2 A card is written as its rank and suit: `As`, `10h`, `Kd`. The suits are `s` spades, `c` clubs,
`h` hearts and `d` diamonds. A joker is `Jo`.

1.3 Two cards **match** if they have the same rank, whatever their suit. Any king matches any king,
and any joker matches any joker.

1.4 The value of a card:

| Card | Value |
|---|---|
| `A` | 1 |
| `2` to `10` | Its number |
| `J`, `Q` | 11, 12 |
| `Ks`, `Kc` | 0 |
| `Kh`, `Kd` | 13 |
| `Jo` | −1 |

1.5 A hand is a row of **positions**, numbered from 0. Each is empty or holds one card, face down.
Cards never move up to fill a gap. Everybody sees which positions are empty.

1.6 The **pile** lies face up. Its top card is the **target**.

1.7 Players sit in a ring. Turns go from each seat to the next higher one, and from the last to seat
0. The **dealer** is a setting. The player whose turn it is, is the **active player**. Until the
   first turn, the dealer counts as the active player.

1.8 **Priority order** starts with the seat after the active player and goes round the ring. The
active player comes last.

1.9 A player who is out (section 9) decides nothing more. "All players" below means those who are
still in.

## 2. Start

2.1 The deck is shuffled. Each player gets the same number of cards, one after the other into
positions 0, 1, 2 and so on. The pile is empty.

2.2 **First look.** All players choose one of their own cards at the same time, and look at it.
Everybody sees which position it was. Only its owner sees the card.

2.3 The seat after the dealer has the first turn.

## 3. A turn

3.1 The active player draws the top card of the deck and looks at it. The turn counts from its
start, before the draw. So a turn in which there is no card left to draw (11.4) counts too.

3.2 The player either **places** it on the pile, or **swaps** it: the drawn card goes face down into
one of the player's positions that holds a card, and the old card goes on the pile. Everybody sees
the position and the old card.

3.3 Then, in this order: pair-making for the placed card (4), the effects of the cards that were
placed (5), hands of players who are out (9), the shuffle step (6), and the call (7).

3.4 The turn passes to the next seat that is still in.

## 4. Pair-making

4.1 Pair-making goes in **rounds**. In each round, all players send a queue at the same time: a list
of places, each a seat and a position, in the order in which they want to try them. The list may be
empty. A place may be in any hand, also in the hand of a player who is out.

4.2 After a round in which nobody tried a card, or after the last round allowed, pair-making ends.

4.3 **Useless entries.** An entry is taken out, and the ones behind it move up, if its position is
empty, if the queue names it a second time, or if the queue is already full. The first of these
reasons counts. This is no fault. Only the sender is told.

4.4 **Contests.** If several players name the same card, only one of them tries it. The others lose
this entry, and each is told so in private, with nothing about who won. Their other entries keep
their numbers. All contests of a round are decided before the first try. These rules decide, each
only among those who are still equal:

1. Who has it earliest in the queue.
2. Who does **not** know the card. A blind guess is quicker than a memory.
3. If all of them know it, who learnt it last.
4. Priority order.

"Know" means that the player's memory (10) has the card at that place when the round starts.

4.5 **Order.** All first entries are tried, then all second entries, and so on. Entries with the
same number are tried in priority order.

4.6 **Not enough cards.** An entry is skipped if the player has no free card left: cards in hand,
less those that were already paired in this round, less those that the player owes, is zero or less.
Whoever lost a contest for this card does not get it back.

4.7 **A try.** The card is turned up for all to see.

- **Right** (it matches the target): it goes on the pile, and is the new target. If it was in
  another player's hand, whoever tried it **owes** a card for that place. It starts no pair-making
  of its own.
- **Wrong**: it is turned down again, and everybody has now seen it. The player gets a penalty card.

4.8 **The end of a round.** Nothing changes in the hands during a round. Then, in this order:

1. The paired cards leave their hands.
2. Everybody who owes cards chooses, all at the same time, which of their own cards go to the places
   they owe. Whoever has fewer cards than they owe gives all of them, in the order of the pairs. The
   rest is forgotten, and those places stay empty. The cards move one player after the other:
   whoever was the first to owe a card comes first, with all of their cards. Cards that are chosen
   at random (8.4) are chosen in the same order.
3. Penalty cards are dealt: first for wrong tries, in the order in which they were tried, and then
   for faults (8.3), by seat.

4.9 **A penalty card** goes from the deck into the first empty position. Nobody looks at it, its new
owner included. If no position is empty, no card is drawn, and the player is out, also when the deck
has no card left (11.4).

## 5. Effects

5.1 After pair-making, the effects of the cards that were placed are used, in the order in which
they were placed. Each belongs to the player who placed or paired the card.

| Card | Effect |
|---|---|
| 6 | Look at one of your own cards |
| 7 | Look at one card of another player |
| J | Swap one of your cards with one of another player, without looking. Or do nothing |
| Q | Look at one of your cards and at one of another player, in either order. Then swap them or not. Or do nothing at all |

5.2 The looks of a six and a seven cannot be declined. After the first look of a queen, the second
one follows.

5.3 Everybody sees who looks, at which place, and which places are swapped. Only the player who
looks sees the card.

5.4 The other player must still be in.

5.5 An effect is lost if there is no card to use it on, if the player is out, or if play has ended.
A card that was placed by a pass (8.2) or dealt from the hand of a player who is out (9.2) has no
effect.

## 6. Shuffle step

6.1 All players except the one who called Kaboom decide at the same time whether to shuffle their
hand. Everybody sees who does.

6.2 A shuffle mixes the cards among the positions that hold one. Nobody knows any longer which card
is where, the owner included.

6.3 There is no shuffle step if play ends with this turn.

## 7. Calling Kaboom

7.1 The active player may call if nobody has called yet, all players who are still in have had
enough turns (a setting), and the turn cap is not reached (11.3). The turn that is being played
counts, and so does a pass.

7.2 Every other player then has one more turn. Play ends when the turn would come back to the seat
that called, also if that player is out by then.

7.3 The caller's hand is not protected. Pairs, jacks and queens still reach it, and the caller still
takes part in pair-making.

## 8. Faults

8.1 A **fault** is a request without a legal answer: too late, not allowed, an error in the bot, or
no bot at all.

One slow answer can make a bot miss several requests, because it is still busy when the next ones
come. Only the first of them counts for penalty cards (8.2, 8.3). The others are **busy faults**:
each costs the move, as any fault does, but no penalty card. They count in 8.5, so a bot that hangs
is out in the end.

8.2 **In a turn**, the drawn card is placed. This is a **pass**. The player gets a penalty card at
once, before pair-making. After a busy fault, there is no penalty card.

8.3 **In pair-making**, the player tries nothing in this round. Every third such fault of the same
player (a setting), counted over the whole game, costs a penalty card. Busy faults are not counted
here.

8.4 **When a card is owed**, it is chosen at random. In an effect, the rest of the effect is lost.
In the first look, the shuffle step and the call, nothing happens.

8.5 A player who reaches a number of faults in a row (a setting, 12) is out at once, before anything
else that follows from the fault. Busy faults count too. Any legal answer starts the count again. A
useless entry in a queue is not a fault.

## 9. Players who are out

9.1 A player is out if a card must enter their hand and no position is empty, after too many faults
in a row, or if the bot is taken out of the match (a forfeit). A player who is out gets no more
penalty cards.

9.2 **The hand is dealt out** on the pile, face up, one card at a time, each time from the lowest
position that holds one. Pair-making follows each card, and then the effects of the pairs that were
made. A card that somebody owes to this hand is dealt out in its turn.

9.3 If the player went out in pair-making, this happens after the effects that follow it. If a
player goes out in an effect, in the first look, in the shuffle step or in the call, it follows at
once, before the next effect. If a player goes out in their turn, pair-making for the card on the
pile, with its effects, comes first.

9.4 One hand is dealt out after the other. Of the hands that are due at the same point, whoever went
out first comes first, and of those who went out in the same round or step, the lowest seat. If
somebody goes out meanwhile, that hand waits.

9.5 Until it is dealt out, a hand can only be used for pairs. No seven, jack or queen reaches it.

## 10. What players know

10.1 The game remembers for each player every card that they saw and where it is now, and sends it
with each request. It works nothing out.

- When a card moves in the open, everybody who knew it still knows it in its new place, since when,
  and how.
- When a card is seen again, the time is new.
- When a hand is shuffled, everybody forgets the places. Each player keeps an entry in the **hand
  history** instead: the cards that they knew in it, perhaps none, and how many cards it had.
- When the pile goes back into the deck, its cards become an entry of the **pile history**, the top
  card included.

10.2 The histories and the **log** of events have a limited length (settings).

10.3 Times are counted in public events. The first one has the number 1. Private events have the
number of the last public one, so that no gap in the numbers gives them away.

## 11. The end

11.1 **Empty hand.** If a player who is still in has no cards after a round, penalty cards included,
pair-making for this card goes on to its end. Then play ends, without effects. This is no victory by
itself.

11.2 **After a call**, see 7.2.

11.3 **Turn cap.** When the players have had a number of turns together (a setting, times the number
of players at the start; passes count), nobody may call any more, and the dealer's next turn is the
last. If the dealer is out, play ends when the turn would pass that seat.

11.4 **No cards.** If the deck is empty when a card is drawn, all of the pile except its top card is
shuffled and becomes the deck. If there is only that card, the round is finished without the missing
cards, and play ends, without another round or effect. This holds also after an empty hand (11.1).

11.5 **One player left.** Play ends when at most one player is still in, and all other hands are
dealt out.

11.6 If hands still have to be dealt out when play ends, that is finished first, with pair-making
after each card. The pairs count, but have no effects.

11.7 If there are several reasons to end, the first one counts.

## 12. Score

12.1 The score is the sum of the values in the hand. The lowest is the best.

12.2 Equal scores share a rank, and the next rank is skipped: 2, 2 and 5 give 1, 1 and 3.

12.3 Players who are out share the last rank: one more than the number of players who are still in.
Their score is the value of their hand when they went out. For too many faults in a row, or a
forfeit, that is when the answer was due: in `pair` the hand at the start of the round, and in
`give` the hand after the paired cards have left.

12.4 If a match is stopped early, for example because its replay is full, the hands count as they
lie. A card that was drawn and not yet played does not count.

## 13. Settings

This page describes one game, which the library runs as one match. A competition plays as many games
as there are players, so that everybody deals once. Each game has its own result, and the bots start
afresh.

A game has 2 to 6 players, and usually 4. Settings that break the game are refused. The upper limits
are technical. The organiser is warned, in the debug messages, about settings outside the last
column.

| Setting | Default | Refused | Usual |
|---|---|---|---|
| `decks` | 1 | Less than 1, more than 4 | |
| `dealt`: cards for each player | 6 | Less than 1, or no card left in the deck | |
| `hand_size`: positions in a hand | 4 × `dealt`, but at most 200 | Less than `dealt`, more than 200 | 2 × `dealt` to 27 × `decks` |
| `dealer`: a seat | 0 | No such seat | |
| `turn_cap`: turns for each player | 150, and 75 more for each further deck | Less than 1 | More than `turns_before_call` |
| `turns_before_call`: turns that each player has had, the current one included (7.1) | 5 × `decks` | Less than 0 | |
| `pair_rounds` (4.2) | 10 | Less than 1 | |
| `queue`: the most entries (4.3) | 8 × `decks` | Less than 1, more than 1000 | |
| `fault_limit`: faults in a row (8.5) | 12 × `decks` | Less than 1 | |
| `faults_per_card` (8.3) | 3 | Less than 1 | |
| `hand_history`: entries for each hand | 10 | Less than 0, more than 20 | |
| `pile_history`: entries | 5 | Less than 0, more than 20 | |
| `log`: public events | 200 × `decks` | Less than 1, more than 800 | |

## 14. Requests

A **place** is `{"seat": 1, "pos": 3}`.

| Phase | Who | Actions |
|---|---|---|
| `first_look` | All | `look` with `pos` |
| `turn` | The active player | `place`, or `swap` with `pos` |
| `pair` | All | `pair` with `queue`, a list of `seat` and `pos` |
| `give` | All who owe a card and have one | `give` with `positions`, exactly as many as are owed, or all if there are fewer. The first goes to the first place owed |
| `six`, `seven` | One player | `look` with `at`, a place |
| `jack` | One player | `skip`, or `swap` with the own `pos` and a place `at` |
| `queen` | One player | `skip`, or `look` with `at` |
| `queen_second` | The same | `look` with `at`: another player's card if the first was the player's own, and the other way round |
| `queen_swap` | The same | `skip` or `swap` |
| `shuffle` | All but the caller | `keep` or `shuffle` |
| `call` | The active player, if a call is allowed (7.1) | `end_turn` or `call` |

A queue may have up to 1000 entries, whatever the setting `queue` is, and may name empty positions.
A seat or position that does not exist is a fault.

Each request comes with this observation:

| Field | What it holds |
|---|---|
| `me` | The player's own seat |
| `clock` | The number of the last public event, or 0 |
| `active`, `dealer`, `caller` | Seats. `caller` is `null` until somebody calls |
| `turns` | How many turns there were, this one included |
| `deck` | The number of cards in the deck |
| `players` | For each seat: `held`, the positions that hold a card; `turns`; and `out` |
| `faults` | The player's own: `in_a_row`, and `pairing` for those that 8.3 counts |
| `pile` | The cards, the target last |
| `known` | The cards that the player knows: `seat`, `pos`, `card`, `since` and `how` |
| `hand_history` | `seat`, `cards`, `size` and `at`, the oldest first |
| `pile_history` | Lists of cards, the oldest first |
| `log` | The last public events. After each of them, the private ones that this player got with it |
| `now` | What the request is about. See below |

`cards` and the lists in `pile_history` are sorted as text. `how` is `looked`, `drawn` or `tried`.
`now` holds `drawn` in `turn`; in `pair`, `round`, which starts at 1 for each card, and `priority`,
the seats that are still in, in priority order; `owed`, the places, in `give`; and `looked`, a list
of entries with `seat`, `pos` and `card`, in `queen_second` and `queen_swap`. Otherwise it is empty.

## 15. Events, and what they teach

Every event has `at`, its time (10.3), and its `kind`. "Knows" is an entry in `known`.

| Event | Fields | What the players know after it |
|---|---|---|
| `looked` | `seat`, `place`, `why`: `first_look`, `six`, `seven` or `queen` | See `seen` |
| `seen`, private | `place`, `card` | This player knows the card, `looked`, since now |
| `turn` | `seat` | |
| `recycled` | `cards`: how many went back | The whole old pile is an entry of the pile history. The pile is its top card |
| `drew` | `seat` | |
| `drawn`, private | `card` | Nothing yet, as the card is in no hand |
| `placed` | `seat`, `card`, `why`, `place` | The card is on the pile. If it came from a hand, nobody knows a card at `place` any more |
| `tried`, wrong | `seat`, `place`, `card`, `right`: `false` | Everybody knows the card, `tried`, since now |
| `tried`, right | The same, `right`: `true` | A `placed` follows |
| `useless`, private | `empty`, `repeat`, `full`: how many entries were taken out for each reason. One event for a queue, and none if all entries are good | |
| `contest_lost`, private | `entries`: the places that this player lost, in the order of the queue. One event for a queue | |
| `given` | `seat`, `pos`, `place` | Whoever knew the card knows it in its new place |
| `penalty` | `seat`, `pos`, `why`: `wrong_try`, `pass` or `fault` | Nobody knows this card |
| `swapped` | `seat`, `pos`, `place`, `why`: `jack` or `queen` | Whoever knew one of the two cards knows it in its new place |
| `no_effect` | `seat`, `why`: `six`, `seven`, `jack` or `queen` | What was seen before stays known |
| `shuffled` | `seat` | Everybody forgets this hand, and gets an entry in the hand history |
| `called` | `seat` | |
| `out` | `seat`, `why`: `hand_full`, `faults` or `forfeit` | Nothing changes: the hand can still be paired |
| `ended` | `why`, and `hands` with all cards | |

- `placed` has as `why`: `play`, `swap`, `pass`, `pair` or `dealt_out`. `seat` is who placed the
  card, or whose hand is dealt out. `place` is `null` for a card that was drawn.
- In a swap of 3.2, `placed` tells everybody about the old card. The active player then knows the
  new card at this place, `drawn`, since the event `drew`. The others know nothing there.
- `no_effect` does not say whether the player declined, failed, or found no card. An effect that is
  lost because the player is out or play has ended has no event.
- `hands` in `ended` has a list for each seat, with the card at each position or `null`.
- `ended` has as `why`: `empty_hand`, `called`, `turn_cap`, `no_cards` or `last_player`. A match
  that is stopped early has the reason `unfinished`.
- After a recycling, the top card is in the pile history and in the pile. Whoever counts cards must
  count it once.
