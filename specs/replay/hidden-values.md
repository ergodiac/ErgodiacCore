# Hidden values

A replay stores the full state of the game at every step, including what some players could not see.
This is how the state marks those values, and how a program shows the state to one viewer. A viewer
in any language must follow it.

The key words "must" and "must not" are requirements.

## Markers

A value that not everyone may see is wrapped in a **hidden marker**:

```json
{"$hidden": {"visible_to": [0], "value": "7h"}}
```

- `visible_to` lists the seats that know the value at this step. They are integers from `0`, all
  different, in increasing order. `[]` means that nobody knows it.
- `value` is any JSON. It may hold more markers.
- Both fields are required, and there are no others.

A value that has been taken out is replaced by a **redacted marker**, which is always exactly:

```json
{"$redacted": true}
```

Every object key that starts with `$` is reserved. An object that has such a key must be exactly one
of these two markers, with no other key.

## Masking

A viewer is one seat, or a spectator, who has no seat. To mask a state, start at the top:

1. For a hidden marker whose `visible_to` holds the viewer's seat, mask its `value`, and put the
   result in place of the marker.
2. For any other hidden marker, put a redacted marker in its place. Nothing from the marker may
   remain: not its `visible_to`, and not the size or shape of its `value`.
3. Leave a redacted marker as it is.
4. Mask each item of a list and each field of any other object. Keep the order of the list and the
   names of the fields.
5. Leave every other value as it is.

A marker inside another is therefore visible only to a seat that both of them list. A spectator sees
no hidden value.

To **reveal** a state, once everyone may see everything, treat every hidden marker as in step 1.

## Errors

An implementation must refuse the whole state, and show none of it, if any of these is true:

- An object has a key that starts with `$`, and is not exactly one of the markers.
- Lists and objects are nested more than **64** deep. The outermost counts as 1. A hidden marker
  counts as 2, because it is one object inside another. The list in `visible_to` is not counted.

Numbers and text must also keep to the limits in [README.md](README.md).

All this applies inside hidden values too, including those that the viewer may not see. An error message
must not quote the state.

A game must also not send a redacted marker, or name a seat that is not in the match. These are
checked when the state arrives from the game.

## Example

Seat 0 holds two cards and seat 1 holds one. The top card of the deck is known to nobody. Seat 0
passed the seven of hearts to seat 1, so both know it.

```json
{
  "turn": 1,
  "hands": [
    [
      {"$hidden": {"visible_to": [0], "value": "2c"}},
      {"$hidden": {"visible_to": [0], "value": "Kd"}}
    ],
    [{"$hidden": {"visible_to": [0, 1], "value": "7h"}}]
  ],
  "deck_top": {"$hidden": {"visible_to": [], "value": "As"}}
}
```

Seat 0 sees:

```json
{
  "turn": 1,
  "hands": [["2c", "Kd"], ["7h"]],
  "deck_top": {"$redacted": true}
}
```

Seat 1 sees:

```json
{
  "turn": 1,
  "hands": [[{"$redacted": true}, {"$redacted": true}], ["7h"]],
  "deck_top": {"$redacted": true}
}
```

A spectator sees:

```json
{
  "turn": 1,
  "hands": [[{"$redacted": true}, {"$redacted": true}], [{"$redacted": true}]],
  "deck_top": {"$redacted": true}
}
```

## Limits

- Masking protects only what the game marked. A value that the game forgot to mark is shown to
  everyone.
- Text is not searched. A message that says "seat 0 drew 2c" gives the card away, unless the message
  is marked too.
- What is outside a marker is public. In the example, everyone sees how many cards each player
  holds. If the number is secret, put the marker around the whole list.
- A redacted marker shows that something is hidden there. If that is secret too, mark something
  larger.
- An unmasked replay holds every hidden value. Mask it before it leaves the server. Masking in the
  viewer's own browser comes too late.
