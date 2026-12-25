//! Python bindings for `ergodiac-native-core`. Keep logic out of this crate.

/// The extension module `ergodiac.native._native`.
#[pyo3::pymodule]
mod _native {
    /// The version of the Rust components.
    #[pyo3::pyfunction]
    fn version() -> &'static str {
        ergodiac_native_core::VERSION
    }
}
