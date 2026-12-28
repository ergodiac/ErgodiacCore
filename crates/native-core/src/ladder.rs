//! The arithmetic of a ladder: points, ratings, the leaderboard, rounds and pauses.
//!
//! The rules are in `specs/ladder/README.md`. The numbers in brackets are its sections.

mod board;
mod pause;
mod points;
mod rating;
mod round;

#[cfg(test)]
mod board_tests;
#[cfg(test)]
mod round_tests;
#[cfg(test)]
mod tests;
#[cfg(test)]
mod vector_tests;

use std::fmt;

pub use board::{Entry, Line, Status, leaderboard};
pub use pause::must_pause;
pub use points::{Ending, game_points, points, ranks};
pub use rating::{GameResult, Rating, rating};
pub use round::{next_game, round, seats};

use crate::random::RandomError;
use crate::seeds::SeedError;

/// The settings of a ladder (2).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Settings {
    /// The old versions of an entry weigh at most as much as so many games. At least 1.
    pub old_games: usize,
    /// With fewer games, a place is provisional.
    pub provisional: usize,
    /// So many failed starts in a row pause a bot.
    pub failed_in_a_row: usize,
    /// So many failed starts among the last [`failed_of`](Self::failed_of) games pause a bot.
    pub failed: usize,
    /// How many of the last games are looked at for [`failed`](Self::failed).
    pub failed_of: usize,
    /// How often a game is played again after a fault of the computer.
    pub repeats: usize,
}

impl Default for Settings {
    fn default() -> Self {
        Self {
            old_games: 40,
            provisional: 80,
            failed_in_a_row: 3,
            failed: 5,
            failed_of: 20,
            repeats: 2,
        }
    }
}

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
    /// Two entries on the ladder have the same name.
    SameName,
    /// The rounds are counted from 1.
    NoRound,
    /// A game was played after the end of its block.
    BlockOver,
    /// The stream of a round was refused.
    Stream(SeedError),
    /// A shuffle was refused.
    Random(RandomError),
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
            Self::SameName => "two entries on a ladder cannot have the same name",
            Self::NoRound => "the rounds are counted from 1",
            Self::BlockOver => "a game was played after the end of its block",
            Self::Stream(error) => return error.fmt(f),
            Self::Random(error) => return error.fmt(f),
        })
    }
}

impl std::error::Error for LadderError {}

impl From<SeedError> for LadderError {
    fn from(error: SeedError) -> Self {
        Self::Stream(error)
    }
}

impl From<RandomError> for LadderError {
    fn from(error: RandomError) -> Self {
        Self::Random(error)
    }
}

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
