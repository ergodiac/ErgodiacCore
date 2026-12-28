//! The leaderboard (5).

use std::collections::BTreeSet;

use super::{GameResult, LadderError, Rating, Settings, rating};

/// Whether an entry plays.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Status {
    /// It plays.
    Active,
    /// It does not play for now, and stays on the leaderboard.
    Paused,
    /// It has left the ladder.
    Gone,
}

/// One entry of a ladder, with everything that it has played.
#[derive(Clone, Debug, PartialEq)]
pub struct Entry {
    /// The name. Only entries that are gone may have the name of another one.
    pub name: String,
    /// The author, who may have several entries.
    pub author: String,
    /// The current version of the bot.
    pub version: String,
    /// Whether it plays.
    pub status: Status,
    /// Its results, also those of old versions. Those of one block are in the order of play.
    pub results: Vec<GameResult>,
}

/// One line of the leaderboard.
#[derive(Clone, Debug, PartialEq)]
pub struct Line {
    /// The name of the entry.
    pub name: String,
    /// Its author.
    pub author: String,
    /// Its rating, with the range.
    pub rating: Rating,
    /// One more than the number of entries with a higher rating.
    pub place: usize,
    /// The best place that the ranges allow.
    pub best: usize,
    /// The worst place that the ranges allow.
    pub worst: usize,
    /// The number of its results.
    pub results: usize,
    /// The number of results of its current version.
    pub current_results: usize,
    /// Whether it has too few results for a firm place.
    pub provisional: bool,
    /// Whether it is paused.
    pub paused: bool,
}

/// The entries that have not left, after a check that their names differ.
pub(super) fn present(entries: &[Entry]) -> Result<Vec<&Entry>, LadderError> {
    let present: Vec<&Entry> = entries
        .iter()
        .filter(|entry| entry.status != Status::Gone)
        .collect();
    let names: BTreeSet<&str> = present.iter().map(|entry| entry.name.as_str()).collect();
    if names.len() < present.len() {
        return Err(LadderError::SameName);
    }
    Ok(present)
}

/// The leaderboard, with the highest rating first.
///
/// The order of the entries given does not matter. An entry's place is never outside `best` and
/// `worst`.
///
/// # Errors
///
/// [`LadderError::SameName`], and those of [`rating`].
pub fn leaderboard(
    players: usize,
    settings: &Settings,
    entries: &[Entry],
) -> Result<Vec<Line>, LadderError> {
    let mut rated = Vec::new();
    for entry in present(entries)? {
        let found = rating(players, settings.old_games, &entry.version, &entry.results)?;
        rated.extend(found.map(|rating| (entry, rating)));
    }
    rated.sort_by(|(a, x), (b, y)| {
        y.value
            .total_cmp(&x.value)
            .then_with(|| a.name.cmp(&b.name))
    });

    let count = |allowed: &dyn Fn(&Rating) -> bool| {
        let matching = rated.iter().filter(|(_, other)| allowed(other));
        matching.count()
    };
    let line = |&(entry, rating): &(&Entry, Rating)| {
        let of_current = |result: &&GameResult| result.version == entry.version;
        Line {
            name: entry.name.clone(),
            author: entry.author.clone(),
            rating,
            place: 1 + count(&|other| other.value > rating.value),
            best: 1 + count(&|other| other.low > rating.high),
            worst: count(&|other| other.high >= rating.low),
            results: entry.results.len(),
            current_results: entry.results.iter().filter(of_current).count(),
            provisional: entry.results.len() < settings.provisional,
            paused: entry.status == Status::Paused,
        }
    };
    Ok(rated.iter().map(line).collect())
}
