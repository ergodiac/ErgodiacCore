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

**The library does not provide a secure sandbox.** A bot runs as an ordinary process with the
permissions of the person who started the match. It can read files, use the network and attack the
computer it runs on. Limits on time and memory do not change that.

- Running your own bot on your own computer is fine.
- Before you run bots written by other people, put them in a container, a virtual machine or a
  separate computer that holds nothing private.
- Treat a game written by someone else in the same way. It is also code that runs on your computer.

A report that a bot can reach files or the network is therefore not a vulnerability in itself. A
way for a bot to change a match result, or to see information that the rules hide from it, is one.

## Supported versions

Nothing has been released yet. Until version 1.0, only the latest release will get security fixes.
