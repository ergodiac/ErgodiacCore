# Protocol

For anyone who writes a bot, a viewer or another tool in a language other than Python. Nothing here
depends on Python or Rust.

## Schemas

`schemas/` holds one [JSON Schema](https://json-schema.org/) (2020-12) file for each message or
format. Every field has a description.

| File | What it describes |
|---|---|
| `engine-to-bot.json` | A message that a bot receives |
| `bot-to-engine.json` | A message that a bot sends |
| `replay-record.json` | One line of a replay file |
| `outcome.json` | The result of a match, as a game reports it |
| `legal-action.json` | One kind of action that a game allows |
| `clock.json` | The time limits of a match |

- **What Ergodiac receives is strict.** A field that the schema does not list is an error, because
  it is probably a spelling mistake.
- **What Ergodiac writes is lenient.** Newer versions may add fields, so your reader must ignore the
  ones it does not know. This applies to every object in the document, however deep. A newer version
  may also add a message type, which the schema refuses. Skip a message whose `type` you do not know
  before you check it.

Some shared types, such as `outcome.json`, also have a strict file of their own. That file is for
checking a value that you send. To check a value inside something that Ergodiac wrote, use the
schema of the whole document.

A schema cannot express every rule. For example, it does not say that `ranks` has one entry for each
score. The descriptions and the specifications below give the rest.

The number at the end of `$id` is the schema's version. It changes only when old readers or old bots
would stop working.

## Specifications

- [`specs/protocol/`](../specs/protocol/): the conversation between Ergodiac and a bot.
- [`specs/replay/`](../specs/replay/): the replay file.
- [`specs/random/`](../specs/random/): seeds and random numbers.

## Changing a schema

The files are generated, so do not edit them. Change the Python types in
`packages/core/src/ergodiac/core/`, then run:

```sh
uv run scripts/write_schemas.py           # write the files
uv run scripts/write_schemas.py --check   # only say which files are out of date
```

A test fails if the files and the types disagree. The types to publish are listed in `schemas.py`.
