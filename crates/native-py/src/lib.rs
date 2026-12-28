//! Python bindings for the Ergodiac Rust crates. Keep logic out of this crate.

#[cfg(target_os = "linux")]
mod supervisor;

/// The extension module `ergodiac.native._native`.
#[pyo3::pymodule]
mod _native {
    #[cfg(target_os = "linux")]
    #[pymodule_export]
    use super::supervisor::{PyBot, PyMatch};

    /// The version of the Rust components.
    #[pyo3::pyfunction]
    fn version() -> &'static str {
        ergodiac_native_core::VERSION
    }
}
