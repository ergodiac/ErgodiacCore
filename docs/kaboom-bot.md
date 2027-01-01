# A bot for Kaboom

Kaboom is a card game with memory, guesses and a little nerve. This page helps you to a bot that plays it
sensibly. First do [your first bot](your-first-bot.md), which installs Ergodiac and explains the commands. The
exact rules are in [`specs/games/kaboom.md`](../specs/games/kaboom.md). `ergodiac games kaboom` prints the short
version, the settings, and an example of what your bot is asked.

## 1. Start from a bot that plays

A bot that moves at random is a bad start here: it names so many wrong cards that its hand is full, or no cards
are left, after a turn or two. Start from the example [`kaboom_bot`](../examples/kaboom_bot/bot.py), which knows every part of the
game. From the folder `bots`, download it and make a copy to work on:

```sh
mkdir kaboom_bot
curl -fL -o kaboom_bot/bot.py https://raw.githubusercontent.com/ergodiac/ErgodiacCore/main/examples/kaboom_bot/bot.py
```

| System | Command, in the folder `bots` |
|---|---|
| Windows | `xcopy kaboom_bot kaboombot\` |
| macOS, Linux | `cp -r kaboom_bot kaboombot` |

Then let it play against the original. A game is best with four players, so name three opponents:

```sh
ergodiac match kaboom kaboombot kaboom_bot kaboom_bot kaboom_bot --matches 100 --seed 1
```

As all four bots play the same way, yours wins about a quarter of the matches. Now you can see whether a change
helps. Keep `--seed 1`, so that every run deals the same hundred games and you compare like with like.
One match says little, so play a hundred or more. A hundred take a few minutes and use about 0.2 GB
in `matches`. You can delete that folder when you no longer need the replays and logs.

## 2. What you are asked

`act` is called for every decision. `request.phase` says which one:

| Phase | The question | How often |
|---|---|---|
| `first_look` | Which of your cards do you look at? | Once |
| `turn` | Place the drawn card, or swap it for one of yours? | In your turn |
| `pair` | Which cards do you think match the one on the pile? | **After every card, in every turn** |
| `give` | Which of your cards do you give for one that you paired from another hand? | After such a pair |
| `six`, `seven` | Which card do you look at? | After you placed or paired one |
| `jack` | Which cards do you swap, without looking? | The same |
| `queen`, `queen_second`, `queen_swap` | Which two cards do you look at, and do you swap them? | The same |
| `shuffle` | Do you mix up your hand, so that nobody knows it any more? | After every turn |
| `call` | Do you call Kaboom? | At the end of your turn |

Most requests are `pair` and `shuffle`, and they come when others have their turn. If your bot is slow, it
misses these first. A missed turn costs a card. Every third missed round of `pair` also costs a card.
A request missed while the bot is still busy costs no card. After 12 faults in a row, including
those while busy, the player is out.

On a `pair` request, your bot can return `{"kind": "pair", "queue": [{"seat": 1, "pos": 2}]}`.
The queue is the list of card positions you want to try, in order. This move tries just one card, at
position 2 in player 1's hand. Seats and positions start at 0.

## 3. What you see

You do not have to remember anything. Each request has all that you ever saw. Cards come as text,
such as `"Ks"` for the king of spades:

```python
seen = request.observation
me = seen["me"]
pile = seen["pile"]  # Empty until the first card is placed.
target = pile[-1] if pile else None  # The card that a pair must match.
mine = seen["players"][me]["held"]  # The positions of my cards.
known = {(card["seat"], card["pos"]): card["card"] for card in seen["known"]}
```

`known` has every card that you saw and **where it is now**, also after it was swapped or given away. When a
hand is shuffled, its cards leave `known`, and `hand_history` keeps what you knew about it. `log` has the last
events, in which you can see what the others do. There, `placed` names the card that went onto the pile,
also after a swap, and `place` is where it came from.

If you count cards: a card that is neither in `pile` nor in `known` is in the deck, or in a hand where you have
not seen it. When the deck is empty, the pile becomes the new deck, and `pile_history` gets the old pile. The top card of that pile stays, so
it is both in `pile_history` and in `pile`. Count it once.

## 4. Ideas

The example is honest and careful, and easy to beat. For instance:

- **Guess.** It pairs only cards that it knows. A wrong guess costs a card, but at the end of a match a right
  one can win it. When is the chance good enough?
- **Be quicker.** If two players name the same card, the earlier place in the queue wins.
  If tied, a guess beats a known card. If both know it, the last to learn it wins.
  Any remaining tie goes in priority order. Put the cards first that others want as well.
- **Call at the right moment.** Change `CALL_AT` and see what happens. Should it depend on how many cards the
  others have?
- **Watch the others.** Somebody who swapped a card into position 2 keeps it for a reason. A jack can fetch it.
- **Hide.** If others looked at your good cards, a shuffle makes them safe, but you forget them as well.

## 5. When something goes wrong

Play a single match by leaving out `--matches 100`. Then `ergodiac replay FOLDER --player 0` shows it step
by step as player 0 saw it. Replace `FOLDER` with the folder that the match named. With `ergodiac match`,
`--show-log` prints what your bot wrote. A name in `request.phase` that your bot does not know, or a move
that is not allowed, is in the log with the reason.
[When your bot fails](when-your-bot-fails.md) explains the messages.

At an event, a match is several games, so that everybody is dealer once. Your bot starts afresh in each.
