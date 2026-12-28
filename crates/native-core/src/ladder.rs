//! The arithmetic of a ladder: points and ratings.
//!
//! The rules are in `specs/ladder/README.md`. The numbers in brackets are its sections.

mod points;
mod rating;

#[cfg(test)]
mod tests;

use std::fmt;

pub use points::{Ending, game_points, points, ranks};
pub use rating::{GameResult, Rating, rating};

/// Why the ladder refused its input.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum LadderError {
    /// A table has fewer than two players.
    TooFewPlayers,
    /// The number of ranks is not the number of players, or a rank is not one more than the number
    /// of players who did better.
    WrongRanks,
    /// A score is not a number.
    WrongScore,
    /// There is no such seat at the table.
    WrongSeat,
    /// The setting `old_games` is 0.
    NoOldGames,
    /// A result has fewer than 0 points, or more than the first place gives.
    WrongPoints,
}

impl fmt::Display for LadderError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(match self {
            Self::TooFewPlayers => "a table needs at least two players",
            Self::WrongRanks => "each rank must be one more than the number of better players",
            Self::WrongScore => "a score must be a number",
            Self::WrongSeat => "a seat must be below the number of players",
            Self::NoOldGames => "old_games must be at least 1",
            Self::WrongPoints => "points must be from 0 to the number of players less 1",
        })
    }
}

impl std::error::Error for LadderError {}

const fn check_players(players: usize) -> Result<(), LadderError> {
    if players < 2 {
        return Err(LadderError::TooFewPlayers);
    }
    Ok(())
}

/// A count as a floating-point number.
#[expect(
    clippy::cast_precision_loss,
    reason = "every number up to 2^53 is exact, and no ladder counts further"
)]
const fn float(count: usize) -> f64 {
    count as f64
}
