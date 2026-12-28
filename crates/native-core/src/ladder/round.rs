//! A round: who plays, who meets whom, and which game of a block comes next (6).

use std::cmp::Reverse;
use std::collections::BTreeMap;

use super::board::present;
use super::{Ending, Entry, LadderError, Status, check_players};
use crate::random::GameRandom;
use crate::seeds::{Seed, game_seed};

/// The tables of a round, each with the names of its entries (6.1 and 6.2).
///
/// The order of a table gives the seats of its first game, and [`seats`] those of the others.
/// There are no tables if no round can be played. The order of the entries given does not matter.
///
/// `master` is the ladder's own master seed, and `number` the number of the round, from 1.
///
/// # Errors
///
/// [`LadderError::TooFewPlayers`], [`LadderError::NoRound`] or [`LadderError::SameName`].
/// [`LadderError::Stream`] and [`LadderError::Random`] stand for limits that no round reaches.
pub fn round(
    players: usize,
    number: u64,
    master: &Seed,
    entries: &[Entry],
) -> Result<Vec<Vec<String>>, LadderError> {
    check_players(players)?;
    if number == 0 {
        return Err(LadderError::NoRound);
    }
    let mut active = present(entries)?;
    active.retain(|entry| entry.status == Status::Active);
    let tables = table_count(players, &active);
    if tables == 0 {
        return Ok(Vec::new());
    }

    let mut random = GameRandom::new(game_seed(master));
    let mut stream = random.stream(&format!("round.{number}"))?;
    active.sort_by(|a, b| a.name.cmp(&b.name));
    stream.shuffle(&mut active)?;

    let chosen = choose(players * tables, tables, &active);
    let mut seated = vec![Vec::with_capacity(players); tables];
    for (i, entry) in chosen.into_iter().enumerate() {
        seated[i % tables].push(entry.name.clone());
    }
    for table in &mut seated {
        stream.shuffle(table)?;
    }
    Ok(seated)
}

/// The largest number of tables that can be filled with at most as many entries of one author.
fn table_count(players: usize, active: &[&Entry]) -> usize {
    let mut by_author: BTreeMap<&str, usize> = BTreeMap::new();
    for entry in active {
        *by_author.entry(&entry.author).or_default() += 1;
    }
    let fits = |&tables: &usize| {
        let available: usize = by_author.values().map(|&count| count.min(tables)).sum();
        available >= tables * players
    };
    (1..=active.len() / players).rev().find(fits).unwrap_or(0)
}

/// Chooses who plays, in the order in which they go to the tables.
///
/// `shuffled` is the order of step 1 of 6.1.
fn choose<'a>(wanted: usize, tables: usize, shuffled: &[&'a Entry]) -> Vec<&'a Entry> {
    // Positions in the shuffled order. This sort and the next one keep the order of equal ones.
    let mut order: Vec<usize> = (0..shuffled.len()).collect();
    order.sort_by_key(|&position| shuffled[position].results.len());

    let mut chosen = Vec::with_capacity(wanted);
    let mut taken: BTreeMap<&str, usize> = BTreeMap::new();
    for position in order {
        let count = taken.entry(&shuffled[position].author).or_default();
        if chosen.len() < wanted && *count < tables {
            *count += 1;
            chosen.push(position);
        }
    }

    chosen.sort_unstable();
    let mut first: BTreeMap<&str, usize> = BTreeMap::new();
    for &position in &chosen {
        first.entry(&shuffled[position].author).or_insert(position);
    }
    chosen.sort_by_key(|&position| {
        let author = shuffled[position].author.as_str();
        (Reverse(taken[author]), first[author])
    });
    chosen
        .into_iter()
        .map(|position| shuffled[position])
        .collect()
}

/// Who has each seat in one game of a block (6.2). The games are counted from 0.
///
/// The player at position `p` of the table has the seat `(p + game) mod n`.
pub fn seats(table: &[String], game: usize) -> Vec<String> {
    let mut seats = table.to_vec();
    if !seats.is_empty() {
        seats.rotate_right(game % table.len());
    }
    seats
}

/// The number of the game of a block that comes next, or `None` if the block is over (6.3).
///
/// `endings` are those of every game of the block so far, in the order of play, with those that
/// were played again. The first game has the number 0. The same number as before means that the
/// game is played again, at the same seats and with a new seed.
///
/// # Errors
///
/// [`LadderError::TooFewPlayers`], or [`LadderError::BlockOver`] if a game was played after the end
/// of the block.
pub fn next_game(
    players: usize,
    repeats: usize,
    endings: &[Ending],
) -> Result<Option<usize>, LadderError> {
    check_players(players)?;
    let mut next = Some(0);
    let mut repeated = 0;
    for ending in endings {
        let game = next.ok_or(LadderError::BlockOver)?;
        next = match ending {
            Ending::DidNotStart(_) => None,
            Ending::HostFault if repeated < repeats => {
                repeated += 1;
                Some(game)
            }
            Ending::Completed(_) | Ending::GameError | Ending::HostFault => {
                repeated = 0;
                Some(game + 1).filter(|&game| game < players)
            }
        };
    }
    Ok(next)
}
