# The supervisor

The supervisor runs the bots of one match. It starts each program, carries lines to and from it, notes
the time, keeps it within its limits and stops it. It reports **facts**. It never decides what a fact
costs a player: [the rules for a match](../match/README.md) do. It does not read what is in a line.

The key words "must" and "must not" are requirements. Every version of the supervisor, in any language,
must pass the same tests.

## Facts

The match loop asks for the next fact about one bot, up to a deadline.

| Fact | Meaning | It carries | The bot afterwards |
|---|---|---|---|
| `reply` | A whole line arrived by the deadline | The line, the time of arrival | Goes on |
| `too_long` | A line has more bytes than allowed. Its bytes are thrown away, up to the next `\n` | The time at which the first byte too many was read | Goes on |
| `timeout` | Nothing arrived by the deadline | The deadline | Goes on |
| `exited` | The program ended, with any code, or closed its output | The code, if there is one | Is stopped |
| `limit_exceeded` | The bot broke a [limit](#limits) | Which limit | Is stopped |
| `not_started` | The system could not start the program | The reason, and whether the bot's own command or files are the cause | Never ran |
| `supervisor_failed` | The supervisor or the machine failed | The reason, for the organiser | Is stopped |

- The facts of one bot come in the order in which they happened. The lines that a bot wrote before it
  ended come before `exited`.
- The last four are final. Whoever asks again gets the same fact again.
- `too_long` is reported at once, without waiting for the `\n`, and once for each line. The line counts
  towards the limit on lines.
- Half a line, without its `\n`, is not a `reply`. If the bot ends, it is thrown away.
- A bot is the program that was started. When it ends, the bot has ended, and the supervisor ends its
  children at once. The lines that are already in the pipe are reported first, and then `exited`. A
  program that starts the real bot must therefore wait for it.
- A child can escape that and hold the output open, so the supervisor must not wait for the output to
  close.
- If a signal ended the program, the code is the number of the signal below zero, such as `-9`. Behind the
  fence it is 128 more than the number, such as `137`, because the fence passes it on in that way.

## The clock

All times come from one clock that never goes backwards, in nanoseconds.

| Question | Rule |
|---|---|
| When does the handshake start? | Just before the program is started. Each bot has its own start |
| When does a move start? | Just before the first byte of the step's messages is written to any bot. It is one moment, and the same for every bot that is asked in the step |
| When does it stop? | When the supervisor has read the `\n` of the line |
| Who notes the time? | The part that reads the bot's output, at once. A busy match loop must not make a bot later |
| What is in time? | A line whose time of arrival is at or before the deadline, even if the loop asks for it later |

- Taking the time and adding the line to the queue must be one action, under one lock. Otherwise the
  loop can find the queue empty at the deadline, although a line had arrived in time.
- Writing must not hold up reading, another bot or the clock. A bot that never reads its input gets a
  `timeout` at its deadline, also when the message is too large for the pipe.

*Example.* Two bots are asked at 0 ms, with 200 ms each. The lines arrive at 150 ms and 190 ms. The loop
is slow, and looks at the second bot only at 230 ms. The fact is still a `reply` at 190 ms.

A match uses `wall_clock`. A match with `cpu_time` is refused, but the processor time that a bot used is
recorded where the system reports it.

## Pausing

Unless the game has `background_thinking`, a bot runs only while the engine waits for it.

- A bot is paused when it has sent `ready`, when its answer has ended a request, and at its deadline.
- It goes on just before the clock of its next request starts, and when the match ends.
- A pause must never silently do nothing. If a bot was only just started and cannot be paused yet, it must be
  paused as soon as it can be, unless it has been told to go on by then.
- The supervisor must be able to end a paused bot, and must keep its other promises for it.
- What the engine writes meanwhile waits until the bot goes on.

The bot loses nothing, but it also gains nothing: work that is left for after the answer is done in the
time of the next request. A bot that was late goes on in the middle of its old calculation.

*Example.* Bot A answers at 20 ms, and the step waits for bot B until 150 ms. A is paused from 20 ms. If
it is asked again at 151 ms, it goes on then, first reads the events that have been sent, and then the
request.

## Limits

| Limit | Value | If it is broken |
|---|---|---|
| A line from a bot, with its `\n` | 65,536 bytes | `too_long` |
| Lines from a bot in the whole match | 101 more than the requests that it was sent | `limit_exceeded` |
| Bytes thrown away from lines that were too long, in the whole match | 1,048,576 | `limit_exceeded` |
| Bytes that still wait for the bot when its answer comes, or at its deadline | 8,388,608 | `limit_exceeded` |
| Standard error kept for each bot | 1,048,576 bytes | The rest is thrown away. The bot goes on |
| Memory of the bot and its children | A setting | `limit_exceeded` where the system reports it. Otherwise the program usually fails, and the fact is `exited` |
| Processes of the bot | A setting | The bot cannot start more |

A bot that is paused cannot read, so what waits for it is judged only at the end of a time in which it
could.

The limit on lines does not depend on how fast anyone reads. A limit on lines that *wait* would, because
the loop reads while it waits for an answer.

The supervisor's own memory must stay small whatever a bot writes. Standard error is never put into the
replay. It is for the bot's author, and may hold anything. The caller gets it for every bot, also for
one that did not start, because it says why.

If the caller asks, the supervisor also keeps the lines that each bot was sent, one file for each bot.
An author can then feed them to the bot again and look for a mistake. The lines hold the bot's seed, so
only the organiser and that bot's author may see them. If they cannot be kept, the fact is
`supervisor_failed`.

## Starting a bot

- The bot runs in its own folder, with a new and short environment. Nothing from the runner's
  environment is passed on except what is needed to find programs, and on Windows `SystemRoot` and
  `SystemDrive`, without which many programs fail. Settings that limit numeric libraries to one thread
  are added.
- Behind the fence a bot may have 1,024 files open, or fewer if the runner may have fewer. It must not be
  able to raise the limit.
- A bot can send open files to itself and leave them on the way. Linux counts them for all programs of the
  user, and refuses to send more for a program that may have fewer files open. So whatever starts the bots
  must get the highest limit that the runner can ask for. That should be at least 65,536. It is usually
  524,288.
- A command that starts with `python` or `python3` uses the Python that runs the match, on every system.
  Any other program is found through `PATH`, or in the bot's folder if its name has a `/`.
- The bot must be able to load other files from its own folder. For Python, this rules out `-I`.
- The bot must inherit no open file or pipe of the runner or of another bot.
- The seed must not be in the environment, the command line or a file.
- Every bot is started from a thread that lives as long as the match. On Linux, a bot can be set to die
  with its parent, and the system counts the end of the *thread* that started it.

## The packages of an event

An organiser can offer every bot of a match the same folder of installed Python packages. Only the
organiser names it, never a bot.

- It is on the import path of Python, after the bot's own folder. `.pth` files in it do nothing.
- Behind the fence every bot sees it at `/packages`, and none can change anything in it. No other setting
  may show something at that place.
- Without the fence nothing stops a bot from changing it, and a bot also finds the packages that are
  installed for the Python that runs the match.
- The match must be refused before it starts if the folder holds
  - at its top, a module with the name of one of Python's own, or `sitecustomize` or `usercustomize`,
  - anywhere, something that is neither a file nor a folder, such as a link, a pipe or a socket, or a name
    that is not UTF-8,
  - the user's home folder, the system's folder for temporary files, the folder of a bot, the replay or the
    files for the authors.
- So must a match whose path to the folder holds the character that separates the parts of the import path:
  `:`, or `;` on Windows.

The supervisor's report, which goes into the header of the replay, then has `packages`, an object with

| Field | Value |
|---|---|
| `names` | What the `.dist-info` folders at the top say is installed, sorted, such as `["numpy==2.5.5"]` |
| `hash` | SHA-256 over one line for each file, in the order of the bytes of its path: the path from the folder, with `/` between the parts, a zero byte, the SHA-256 of the file in lower-case hexadecimal, and `\n` |

These files do not count for the hash, because they differ from one computer to another: everything in a
folder called `__pycache__`, and at the top everything in `bin`, `Scripts` and `.dist-info` folders and
every name that starts with `.`. Whoever installs the same versions for the same kind of computer and
Python can so compare the hash.

Python runs the compiled files in `__pycache__` in place of the others, and does not notice if somebody has
changed them. The hash does not show it either. So a folder that bots have used without the fence must not
be used for a ranked match. The supervisor cannot find that out.

## Stopping a bot

1. Close its input. The `end` message, if there is one, has been written before that.
2. Wait up to 1,000 ms for it to exit. All the bots of a match share this time.
3. End it by force, with all its children. This step is also done if the bot exited by itself, because
   it may have left children.

When the bot has ended and its children have been ended, the supervisor must send no signal to its process
or its process group any more, not even to pause it. Nobody is left there, and the system may give the number
to a program that is not a bot.

A bot that broke a limit, sent `error` or did not start is ended by force at once. When the match is
over, no process of any bot may be left, except where the table below says so. This must also hold if
the match fails.

## What each system enforces

The supervisor must report which of these hold in this match, from a test and not from the name of the
system. The replay's header records it. The same report has `implementation`, a short name for the version of
the supervisor that ran, such as `"python"`. Each version has its own.

| | Linux with the fence | Linux without it | Windows | macOS |
|---|---|---|---|---|
| Time, lines and bytes | Yes | Yes | Yes | Yes |
| All children end with the bot | Yes | Not one that leaves its process group | Yes, by a job object | Not one that leaves its process group |
| The bots end if the runner is killed | Yes | Paused ones, unless they left their process group or the runner was started with `nohup` | Yes | As on Linux without the fence |
| Limit on memory | Yes, with children | For each process | Yes, with children | No |
| Paused with all its children | Yes | Not one that leaves its process group | Only the bot itself | Not one that leaves its process group |
| Limit on processes | Yes | No | Yes | No |
| The runner's memory, with the seed, cannot be read | Yes | **No** | **No** | **No** |
| Other files, such as the replay and other bots, cannot be read | Yes | **No** | **No** | **No** |
| No network | Yes | No | No | No |
| A processor core for each bot | Yes | If asked for | No | No |

- **A ranked match needs every row**, so it runs only on Linux with the fence. The supervisor
  must try each protection before the match, and refuse with the reason if one does not hold.
- Any other match may run without the fence. The organiser must be told in plain words that the bots
  can read their files and the seed.
- The fence shows a bot only its own folder, the folders of its language, [the packages of the
  event](#the-packages-of-an-event), and a private temporary folder. The list is a setting.
- The fence does not stop two bots that work together from signalling each other, such as by a lock on a file
  that both can read, or by how busy they keep the computer.
- A bot belongs to the user who owns the files that it is shown, and may share them with other bots. So the
  fence must refuse calls that act on a file which is open only for reading: of `fcntl`, everything
  but copying open files, their flags and locks (a lease makes all others wait for the file, and a hint stays
  for a later bot to read), and also `inotify`, `fanotify` and `posix_fadvise`. It must also refuse `io_setup`,
  because the whole computer shares how many of these there can be.
- These remain, and are accepted: locks, which hold up only programs that ask for the same lock; seeing or
  changing which parts of a file are in the computer's memory (`madvise`, `mincore`), which costs others at
  most the time to read them again; and writing out what waits for the disk (`sync`).
- Two threads of one processor core count as one core, also if the organiser names the cores. If matches
  run side by side, the organiser must give each of them other cores.
- If something around the bot fails, such as the fence, the fact is `not_started`, and the bot is not the
  cause.
- The fence must also hide the services of the system. Otherwise a bot can ask one of them to start a
  program outside it.
