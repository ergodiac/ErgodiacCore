# ergodiac-viewers

Replay viewers: a text viewer first, a web viewer later.

**Status:** pre-alpha. The text viewer works for every game. Names may still change.

```python
from ergodiac.core.replay_file import read_replay
from ergodiac.viewers.text import text_view

for line in text_view(read_replay("match.jsonl"), player=0):
    print(line)
```

`player=0` leaves out what player 0 could not see.

For contributors: **does not belong here:** anything that reads a game's internal state. Viewers read replay frames only.

Part of [Ergodiac](https://github.com/ergodiac/ErgodiacCore). Licensed under Apache-2.0.
