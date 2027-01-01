# ergodiac-native

Optional Rust versions of a few Ergodiac components, such as the bot supervisor. Everything here
also exists in Python, and Ergodiac works without this package. Linux wheels only for now.

**Status:** includes the Rust bot supervisor. Pre-alpha, and not on PyPI.

For contributors: **does not belong here:** anything without a Python version in another package.

This package is not a member of the uv workspace, so that working on the Python packages does not
need a Rust toolchain. The Rust code is in `crates/`.

Part of [Ergodiac](https://github.com/ergodiac/ErgodiacCore). Licensed under Apache-2.0. The
compiled module also contains tables under Unicode-3.0, whose notice is in `LICENSE-THIRD-PARTY`.
