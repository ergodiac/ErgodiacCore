# Rust crates

- `native-core`: the pure Rust components used by the Python bindings.
- `native-supervisor`: lines, limits and facts for the Rust supervisor.
- `native-py`: Python bindings for `native-core`, with no logic of their own.

The crates are private to the project. The optional `ergodiac-native` package (`packages/native`)
builds `native-core` and `native-py`. The Rust components must agree with their Python versions.
