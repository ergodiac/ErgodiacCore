# Specifications

What the code must do, in a form that the code can be checked against: written rules, Hypothesis
properties, and expected results worked out by hand. The reasons are in
[ADR-0002](../docs/adr/0002-guard-the-checks.md).

This folder is protected, together with the other paths in [PROTECTED](PROTECTED). A pull request
that changes one of them needs the `spec-change` label from the maintainer.

`test_count_baseline.json` is the lowest number of tests that CI accepts. See
`scripts/check_test_count.py`.
