# A bot for Kaboom

Kaboom is a card game with memory, guesses and a little nerve. This page helps you to a bot that plays it
sensibly. First do [your first bot](your-first-bot.md), which installs Ergodiac and explains the commands. The
exact rules are in [`specs/games/kaboom.md`](../specs/games/kaboom.md). `ergodiac games kaboom` prints the short
version, the settings, and an example of what your bot is asked.

## 1. Start from a bot that plays

A bot that moves at random is a bad start here: it names so many wrong cards that its hand is full after a turn
or two. Start from the example [`kaboom_bot`](../examples/kaboom_bot/bot.py), which knows every part of the
game. If you followed the first guide, it is in the folder that you downloaded. Copy it, under a name of your
own:

| System | Command, in the folder `bots` |
|---|---|
| Windows | `xcopy ErgodiacCore-main\examples\kaboom_bot mybot\` |
| macOS, Linux | `cp -r ErgodiacCore-main/examples/kaboom_bot mybot` |

Then let it play against the original. A game is best with four players, so name three opponents:

```sh
ergodiac match kaboom mybot kaboom_bot kaboom_bot kaboom_bot --matches 100
```

(For `kaboom_bot`, write the whole path of the example.) As the two bots are still the same, yours wins about a
quarter of the matches. Now you can see whether a change helps. One match says little, because the cards decide
a lot, so always play a hundred or more.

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
misses these first. A missed turn costs a card, and so does every third missed round of `pair`. What it misses while
it is still busy with an earlier request costs only the move, but after 12 missed requests in a row you are out.

## 3. What you see

You do not have to remember anything. Each request has all that you ever saw:

```python
seen = request.observation
me = seen["me"]
target = seen["pile"][-1]  # The card that a pair must match.
mine = seen["players"][me]["held"]  # The positions of my cards.
known = {(card["seat"], card["pos"]): card["card"] for card in seen["known"]}
```

`known` has every card that you saw and **where it is now**, also after it was swapped or given away. When a
hand is shuffled, its cards leave `known`, and `hand_history` keeps what you knew about it. `log` has the last
events, in which you can see what the others do.

If you count cards: a card that is neither in `pile` nor in `known` is in the deck, or in a hand where you have
not seen it. When the deck is empty, the pile becomes the new deck, and `pile_history` gets the old pile. The top card of that pile stays, so
it is both in `pile_history` and in `pile`. Count it once.

## 4. Ideas

The example is honest and careful, and easy to beat. For instance:

- **Guess.** It pairs only cards that it knows. A wrong guess costs a card, but at the end of a match a right
  one can win it. When is the chance good enough?
- **Be quicker.** If two players name the same card, the one who has it earlier in the queue gets it, and then the one
  who does *not* know it. So put the cards first that others want as well.
- **Call at the right moment.** Change `CALL_AT` and see what happens. Should it depend on how many cards the
  others have?
- **Watch the others.** Somebody who swapped a card into position 2 keeps it for a reason. A jack can fetch it.
- **Hide.** If others looked at your good cards, a shuffle makes them safe, but you forget them as well.

## 5. When something goes wrong

`ergodiac replay matches/0001 --player 0` shows a match step by step as player 0 saw it, and `--show-log` prints
what your bot wrote. A name in `request.phase` that your bot does not know, or a move that is not allowed, is in
the log with the reason. [When your bot fails](when-your-bot-fails.md) explains the messages.

At an event, a match is several games, so that everybody is dealer once. Your bot starts afresh in each.
