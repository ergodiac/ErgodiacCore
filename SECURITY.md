# Security policy

## Report a vulnerability

Please do not report security problems in public issues, pull requests or discussions. Use either:

- **GitHub (preferred):** the "Report a vulnerability" button on this repository's Security tab.
- **Email:** security@ergodiac.com.

Please include the version or commit, the steps to reproduce the problem, what you expected, and
whether you have told anyone else. Test only on systems that you own, and do not access other
people's data.

## What to expect

Ergodiac has one part-time maintainer. We aim to acknowledge a report within 3 working days, and to
say how serious we think it is within 14 days. Please give us 90 days to fix the problem before you
publish it, or agree a different date with us. We will credit you if you wish.

## Running other people's bots

A ranked match runs behind the fence, on Linux systems that have what the fence needs (see
[Running a match](docs/running-a-match.md)). Ergodiac tries the protections before the first
match of a process, and refuses to play a ranked match if one fails. A ranked ladder tries them before
its first game and again every 30 minutes. So keep the system as it is while matches or a ladder run.

Behind a working fence, a bot must be unable to read the runner's memory, read files outside those it
is shown, or use the network. A way round any of these protections in a ranked match is a
vulnerability. One limit is known and is not: two bots that work together can signal each other, such
as by how busy they keep the computer.

An unranked match may run without the fence. A bot then runs as an ordinary process with the
permissions of the person who started the match. It can read their files and the match seed, change
files such as the replay, use the network and attack the computer. This is expected and is not a
vulnerability in itself.

In every match, a bot must not be able to change a result against the rules, or to learn what the
rules hide, by the messages that it sends and receives. A way to do so is a vulnerability.

A game is trusted code. It runs in the match process, outside the fence. Treat a game written by a
stranger like any other program from a stranger.

Running your own bot on your own computer is fine. For bots written by strangers, use a container,
a virtual machine or a separate computer that holds nothing private, even with the fence. Never offer
a ranked match a `packages` folder that bots have used without the fence. They could have changed it,
and no check finds that out.

## Supported versions

Nothing has been released yet. Until version 1.0, only the latest release will get security fixes.
