//! The rating of one entry, with its range (4).

use std::collections::BTreeMap;

use super::{LadderError, check_players, float};

/// The result of one game for one entry.
#[derive(Clone, Debug, PartialEq)]
pub struct GameResult {
    /// The number of the block. No two blocks of a ladder have the same number.
    pub block: u64,
    /// The version of the bot that played.
    pub version: String,
    /// The points, from 0 to one less than the number of players, in steps of one half.
    pub points: f64,
}

/// A rating, and how much luck may be in it.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Rating {
    /// The average number of points.
    pub value: f64,
    /// The lower end of the range.
    pub low: f64,
    /// The upper end of the range.
    pub high: f64,
}

/// The rating of an entry, or `None` if it has no results.
///
/// The results of one block must be in the order in which the games were played. The order of the
/// blocks does not matter. Every result of a version other than `current` is an old one.
///
/// The rating is never more than the most points that a game gives, and never outside its range. Two
/// entries that always get the same points have equal ratings, whatever their weights are.
///
/// # Errors
///
/// [`LadderError::TooFewPlayers`], [`LadderError::NoOldGames`] or [`LadderError::WrongPoints`].
pub fn rating(
    players: usize,
    old_games: usize,
    current: &str,
    results: &[GameResult],
) -> Result<Option<Rating>, LadderError> {
    check_players(players)?;
    if old_games == 0 {
        return Err(LadderError::NoOldGames);
    }
    let most = float(players - 1);
    if !results
        .iter()
        .all(|result| (0.0..=most).contains(&result.points))
    {
        return Err(LadderError::WrongPoints);
    }
    if results.is_empty() {
        return Ok(None);
    }

    let is_old = |result: &GameResult| result.version != current;
    // The rating comes from the points without their weights, whose sums are exact (4.6).
    let (mut old_points, mut current_points) = (0.0, 0.0);
    let mut old = 0;
    for result in results {
        if is_old(result) {
            old_points += result.points;
            old += 1;
        } else {
            current_points += result.points;
        }
    }
    let (value, old_weight) = if old > old_games {
        let old_share = float(old_games) * old_points / float(old);
        let games = float(old_games) + float(results.len() - old);
        (
            (old_share + current_points) / games,
            float(old_games) / float(old),
        )
    } else {
        ((old_points + current_points) / float(results.len()), 1.0)
    };

    // P(b) and W(b) of each block, in the order of the numbers of the blocks.
    let mut blocks: BTreeMap<u64, (f64, f64)> = BTreeMap::new();
    for result in results {
        let weight = if is_old(result) { old_weight } else { 1.0 };
        let (points, weights) = blocks.entry(result.block).or_insert((0.0, 0.0));
        *points += weight * result.points;
        *weights += weight;
    }

    if blocks.len() == 1 {
        let (low, high) = (0.0, most);
        return Ok(Some(Rating { value, low, high }));
    }

    // A loop and not `sum`, which does not promise where it starts.
    let (mut squares, mut all_weights) = (0.0, 0.0);
    for (points, weights) in blocks.values() {
        let difference = points - value * weights;
        squares += difference * difference;
        all_weights += weights;
    }
    let count = float(blocks.len());
    let error = (squares * count / (count - 1.0)).sqrt() / all_weights;
    Ok(Some(Rating {
        value,
        low: (value - 1.96 * error).max(0.0),
        high: (value + 1.96 * error).min(most),
    }))
}
