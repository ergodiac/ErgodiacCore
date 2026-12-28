# ADR-0010: A second supervisor, in Rust

- **Status:** Proposed
- **Date:** 2026-12-28

## Context

The supervisor starts the bots, carries their lines, notes the time, pauses them and ends them. Its rules are
in [specs/supervisor](../../specs/supervisor/README.md). The Python version serves each bot with four threads,
and all of them share Python's one lock with the match loop. So the thread that reads an answer must first
wait until other Python code lets go. While another calculation in Python ran, an answer was stamped about
10 ms late, and during one long call into C, such as reading a large JSON text, more than 50 ms late. The
rules say that a busy match loop must not make a bot later.

[ADR-0005](0005-match-loop-and-supervisor.md) kept the supervisor apart from the match loop so that it could
be written again in Rust. The question is how much of it, and in what form.

## Options

1. **A Rust module inside the runner**, in the optional package `ergodiac-native`. Its own thread takes the
   times and never waits for Python. A crash of the module would end the runner, and with it the match.
2. **A Rust program beside the runner, which it talks to over a pipe.** The part that reads what strangers wrote
   would then not share its memory with the seed. It needs a message format, a second program in the package,
   rules for when one of the two dies, and time for each message between them.
3. **Either of these, with the fence in Rust too.** Then there are two fences. A hole in one of them could
   stay unnoticed, because the other passes its tests.

## Decision

Option 1. The fence stays in Python, and there is only one.

| Moves to Rust | Stays in Python, for both versions |
|---|---|
| Starting the program, its lines and their times | The command of the fence and its filter of system calls |
| The limits on lines and bytes, the standard error, the copies for authors | Trying out the fence before a match |
| Pausing, stopping, and the reason for the end | The packages of an event, finding the program, the environment |

The Python version of the left column stays. Windows and macOS use only that.

- **A plan and a starter.** `Launcher.launch` does two things today: it decides how a bot is started, and it
  starts it. These come apart. A launcher makes a *plan*, which is plain data: the command, the environment, the
  folder, and what to hand over in files without a name. A *starter* carries it out, in Python or in Rust. The
  trial of the fence uses the same supervisor as the match. Otherwise it would say nothing about the match.
- **`Launched.process` goes.** It is a `subprocess.Popen`, which Rust cannot give. The supervisor reports the
  same as facts. This and the new form of `Launcher` are the changes to the library's public interface.
- **Which version runs.** The Rust version is used where `ergodiac-native` is installed. The environment
  variable `ERGODIAC_SUPERVISOR` can ask for `rust` or `python`. If it asks for `rust` and the package is
  missing, that is an error. So is an installed package that belongs to another version of Ergodiac, unless
  `python` was asked for. The runner never changes to Python silently, and the replay names the version that ran.
- **One new dependency, `rustix`** (Apache-2.0, with or without the LLVM exception, or MIT). It offers safe
  functions for what Rust's own library lacks: waiting for many files at once, handles for processes, signals to
  a group, limits and files without a name. It brings `linux-raw-sys` and `bitflags`, under the same kinds of
  licence. All three are already in `Cargo.lock`, for tests.
- **No `unsafe` code of our own.** `unsafe_code = "forbid"` stays for every crate. Without `rustix` we would have
  to write such code ourselves.
- **Linux on x86-64 and ARM64 only.** The system calls get a crate of their own, so that `native-core` stays free
  of them.

## Consequences

- A calculation in Python no longer makes an answer look late. Matches do not become much faster: most of
  the time goes to the bots, and most of a start to the tools of the fence.
- Two versions must be kept equal for as long as both exist. One set of tests judges both, so a test
  may use only the public interface. What only one version has is tested in a file of its own.
- One Rust thread serves all the bots of a match. So nothing on it may wait: not the question to systemd why a
  bot ended, and not a slow disk that takes the copies for authors.
- The fence ends a bot together with the *thread* that started it. The trial uses that today: it lets such a
  thread end, and looks whether the bot has gone. If a Rust thread starts the bots, the trial must check in
  another way that they end with the runner.
- A signal such as Ctrl+C must still reach Python while the match loop waits inside Rust.
- `rustix` holds much `unsafe` code, and we trust its authors with it.
- Whoever writes a launcher of their own must change it. Nothing has been published yet.
- Until the Rust version is there, nothing changes for anybody.

We would look at this again if a fault in the module ends a runner, or if somebody finds a way from the lines of
a bot to the memory of the runner. A program of its own would then be worth its price.
