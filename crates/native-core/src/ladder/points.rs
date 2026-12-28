//! The points of one game (3).

use super::{LadderError, check_players, float};

/// How a game ended.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Ending {
    /// It is completed, with the rank of each seat.
    Completed(Vec<usize>),
    /// It is void, because the bots in these seats did not start. This also holds if there was a
    /// fault without a seat as well.
    DidNotStart(Vec<usize>),
    /// It is void after a fault of the game.
    GameError,
    /// It is void after a fault of the computer.
    HostFault,
}

/// The ranks that follow from the scores (3.1). Equal scores share a rank.
///
/// # Errors
///
/// [`LadderError::WrongScore`] if a score is not a number.
pub fn ranks(scores: &[f64], higher_wins: bool) -> Result<Vec<usize>, LadderError> {
    if scores.iter().any(|score| score.is_nan()) {
        return Err(LadderError::WrongScore);
    }
    let better = |other: f64, own: f64| {
        if higher_wins {
            other > own
        } else {
            other < own
        }
    };
    let rank = |&own| 1 + scores.iter().filter(|&&other| better(other, own)).count();
    Ok(scores.iter().map(rank).collect())
}

/// The points of each player of a completed game (3.2).
///
/// # Errors
///
/// [`LadderError::TooFewPlayers`], or [`LadderError::WrongRanks`] if the ranks do not follow the
/// rule of 3.1, such as 1, 2, 2, 3.
pub fn points(ranks: &[usize]) -> Result<Vec<f64>, LadderError> {
    check_players(ranks.len())?;
    let points = |&rank: &usize| {
        let better = ranks.iter().filter(|&&other| other < rank).count();
        if rank != better + 1 {
            return Err(LadderError::WrongRanks);
        }
        let sharing = ranks.iter().filter(|&&other| other == rank).count();
        Ok(float(ranks.len() - rank) - float(sharing - 1) / 2.0)
    };
    ranks.iter().map(points).collect()
}

/// The points of each seat, or `None` for a seat that gets no result (3.3).
///
/// The list has one place for each player, so `players` must be a number for which there is memory.
///
/// # Errors
///
/// Those of [`points`], and [`LadderError::WrongRanks`] or [`LadderError::WrongSeat`] if the ending
/// does not fit the number of players.
pub fn game_points(players: usize, ending: &Ending) -> Result<Vec<Option<f64>>, LadderError> {
    check_players(players)?;
    let mut given = vec![None; players];
    match ending {
        Ending::Completed(ranks) if ranks.len() != players => return Err(LadderError::WrongRanks),
        Ending::Completed(ranks) => given = points(ranks)?.into_iter().map(Some).collect(),
        Ending::DidNotStart(seats) => {
            for &seat in seats {
                *given.get_mut(seat).ok_or(LadderError::WrongSeat)? = Some(0.0);
            }
        }
        Ending::GameError | Ending::HostFault => {}
    }
    Ok(given)
}
