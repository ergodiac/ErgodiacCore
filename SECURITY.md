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

A ranked match runs behind the fence on Linux systems that support it. The protections are
tested before use. The runner refuses a ranked match if any protection fails.

Behind a working fence, a bot must be unable to read the runner's memory, read files outside
those it is shown, or use the network. A way round any of these protections in a ranked match
is a vulnerability.

An unranked match may run without the fence. A bot then runs as an ordinary process with the
permissions of the person who started the match. It can read their files and the match seed,
use the network and attack the computer. This is expected and is not a vulnerability in itself.

A way for a bot to change a result against the rules or see what the active protections promise
to hide is a vulnerability.

A game is trusted code. It runs in the match process, outside the fence.

Running your own bot on your own computer is fine. For bots written by strangers, use a container,
a virtual machine or a separate computer that holds nothing private, even with the fence.

## Supported versions

Nothing has been released yet. Until version 1.0, only the latest release will get security fixes.
