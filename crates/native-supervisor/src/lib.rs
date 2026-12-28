//! Lines, limits and facts for the bot supervisor.

pub mod facts;
pub mod lines;
#[cfg(target_os = "linux")]
pub mod program;
pub mod record;
#[cfg(target_os = "linux")]
pub mod watch;

#[cfg(test)]
mod lines_tests;
#[cfg(test)]
mod record_tests;
