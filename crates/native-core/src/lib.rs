//! Pure Rust components for Ergodiac. This crate never depends on Python.

mod chacha;
pub mod ladder;
pub mod random;
pub mod seeds;

#[cfg(test)]
mod random_tests;

/// The version shared by every Ergodiac package.
pub const VERSION: &str = env!("CARGO_PKG_VERSION");

/// Reports whether a package of the given version can be used with this one.
///
/// All Ergodiac packages are released together, so only an equal version matches.
pub fn is_compatible(version: &str) -> bool {
    version == VERSION
}

#[cfg(test)]
mod tests {
    use proptest::prelude::*;

    use super::{VERSION, is_compatible};

    #[test]
    fn own_version_is_compatible() {
        assert!(is_compatible(VERSION));
    }

    proptest! {
        #[test]
        fn version_with_any_suffix_is_incompatible(suffix in ".+") {
            let other = format!("{VERSION}{suffix}");
            prop_assert!(!is_compatible(&other));
        }
    }
}
