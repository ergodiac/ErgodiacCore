//! When an entry is paused (7).

use super::Settings;

/// Whether the current version of an entry must be paused (7.1).
///
/// `failed_starts` says of each result of the current version, in the order of play, whether the
/// bot did not start. If the entry was paused before, it holds only the results since it plays
/// again (7.2).
///
/// A rule never holds with fewer results than failed starts that it asks for. A setting of 0
/// failed starts asks for none, and so always pauses.
pub fn must_pause(settings: &Settings, failed_starts: &[bool]) -> bool {
    let last = |count: usize| failed_starts.iter().rev().take(count);
    let failed = |count| last(count).filter(|&&failed| failed).count();
    failed(settings.failed_in_a_row) >= settings.failed_in_a_row
        || failed(settings.failed_of) >= settings.failed
}
