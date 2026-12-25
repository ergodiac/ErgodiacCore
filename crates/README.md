# Rust crates

- `native-core`: the Rust components, with no dependency on Python.
- `native-py`: Python bindings for `native-core`, with no logic of their own.

Both are built into the optional `ergodiac-native` package (`packages/native`) and are not
published on crates.io. Every component here also has a Python version, which must give the same
results.
