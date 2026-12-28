//! Tests of rounds against `specs/ladder/README.md`.

use std::collections::BTreeSet;

use proptest::prelude::*;

use super::{Ending, Entry, GameResult, LadderError, Status, next_game, round, seats};
use crate::random::GameRandom;
use crate::seeds::{Seed, game_seed};

const MASTER: Seed = Seed::from_bytes([7; 32]);

/// An active entry with so many results.
fn entry(name: &str, author: &str, results: usize) -> Entry {
    let result = GameResult {
        block: 1,
        version: "one".to_owned(),
        points: 0.0,
    };
    Entry {
        name: name.to_owned(),
        author: author.to_owned(),
        version: "one".to_owned(),
        status: Status::Active,
        results: vec![result; results],
    }
}

/// Entries that are named after their author and a number.
fn entries(counts: &[usize]) -> Vec<Entry> {
    let of_author = |(author, &count): (usize, &usize)| {
        (0..count).map(move |i| entry(&format!("{author}-{i}"), &author.to_string(), 0))
    };
    counts.iter().enumerate().flat_map(of_author).collect()
}

fn table_count(players: usize, counts: &[usize]) -> usize {
    round(players, 1, &MASTER, &entries(counts)).unwrap().len()
}

fn author(name: &str) -> &str {
    name.split_once('-').unwrap().0
}

#[test]
fn number_of_tables_is_limited_by_entries_and_authors() {
    assert_eq!(table_count(4, &[1; 3]), 0);
    assert_eq!(table_count(4, &[1; 4]), 1);
    assert_eq!(table_count(4, &[1; 11]), 2);
    assert_eq!(table_count(4, &[2; 4]), 2);
    // Two authors cannot fill a table of three, however many entries they have.
    assert_eq!(table_count(3, &[50, 50]), 0);
    assert_eq!(table_count(2, &[50]), 0);
    // An author with very many entries plays as often as the others make possible.
    assert_eq!(table_count(2, &[1000, 1, 1, 1]), 3);
    assert_eq!(table_count(4, &[1000, 1, 1, 1, 1, 1, 1]), 2);
    assert_eq!(table_count(4, &[]), 0);
}

#[test]
fn paused_and_gone_entries_do_not_play() {
    let mut given = entries(&[1; 4]);
    given[1].status = Status::Paused;
    given[2].status = Status::Gone;
    let mut names = round(2, 1, &MASTER, &given).unwrap().concat();
    names.sort_unstable();
    assert_eq!(names, ["0-0", "3-0"]);
}

#[test]
fn entries_with_the_most_results_sit_out() {
    let given = [
        entry("a", "a", 9),
        entry("b", "b", 3),
        entry("c", "c", 0),
        entry("d", "d", 8),
        entry("e", "e", 9),
    ];
    for number in 1..20 {
        let names = round(3, number, &MASTER, &given).unwrap().concat();
        let names: BTreeSet<&str> = names.iter().map(String::as_str).collect();
        assert_eq!(names, BTreeSet::from(["b", "c", "d"]));
    }
}

#[test]
fn an_author_with_too_many_entries_leaves_out_the_one_with_the_most_results() {
    let mut given = entries(&[3, 1, 1]);
    for (one, count) in given.iter_mut().zip([0, 1, 0, 9, 9]) {
        one.results = entry("", "", count).results;
    }
    for number in 1..20 {
        let mut names = round(2, number, &MASTER, &given).unwrap().concat();
        names.sort_unstable();
        assert_eq!(names, ["0-0", "0-2", "1-0", "2-0"]);
    }
}

#[test]
fn draws_and_tables_follow_the_steps_of_the_rules() {
    // Nobody sits out. Authors 0 and 2 have two entries each, and go to the tables first.
    let given = entries(&[2, 1, 2, 1]);
    for number in 1..20 {
        let mut random = GameRandom::new(game_seed(&MASTER));
        let mut stream = random.stream(&format!("round.{number}")).unwrap();
        let mut order: Vec<&str> = given.iter().map(|entry| entry.name.as_str()).collect();
        stream.shuffle(&mut order).unwrap();

        let first = |wanted: [&str; 2]| {
            let mut authors = order.iter().map(|name| author(name));
            authors.find(|author| wanted.contains(author)).unwrap()
        };
        let mut authors = if first(["0", "2"]) == "0" {
            vec!["0", "2"]
        } else {
            vec!["2", "0"]
        };
        authors.extend(if first(["1", "3"]) == "1" {
            ["1", "3"]
        } else {
            ["3", "1"]
        });
        let of = |wanted| order.iter().filter(move |name| author(name) == wanted);
        let line: Vec<&&str> = authors.into_iter().flat_map(of).collect();

        let mut expected = [[0, 2, 4], [1, 3, 5]].map(|table| table.map(|i| (*line[i]).to_owned()));
        for table in &mut expected {
            stream.shuffle(table).unwrap();
        }
        let expected = expected.map(Vec::from).to_vec();
        assert_eq!(round(3, number, &MASTER, &given), Ok(expected));
    }
}

#[test]
fn wrong_input_for_a_round_is_refused() {
    let given = entries(&[1; 4]);
    let refused = |players, number| round(players, number, &MASTER, &given).unwrap_err();
    assert_eq!(refused(1, 1), LadderError::TooFewPlayers);
    assert_eq!(refused(2, 0), LadderError::NoRound);
    let twice = [given.clone(), given].concat();
    assert_eq!(round(2, 1, &MASTER, &twice), Err(LadderError::SameName));
}

#[test]
fn everybody_moves_on_by_one_seat() {
    let table = ["a", "b", "c"].map(str::to_owned);
    assert_eq!(seats(&table, 0), ["a", "b", "c"]);
    assert_eq!(seats(&table, 1), ["c", "a", "b"]);
    assert_eq!(seats(&table, 5), ["b", "c", "a"]);
    assert_eq!(seats(&[], 5), [""; 0]);
}

#[test]
fn next_game_depends_on_how_the_last_ones_ended() {
    let done = || Ending::Completed(vec![1, 2]);
    let (error, host) = (Ending::GameError, Ending::HostFault);
    let failed = Ending::DidNotStart(vec![1]);
    let next = |endings: &[Ending]| next_game(2, 2, endings);
    assert_eq!(next(&[]), Ok(Some(0)));
    assert_eq!(next(&[done()]), Ok(Some(1)));
    assert_eq!(next(&[done(), done()]), Ok(None));
    assert_eq!(next(std::slice::from_ref(&error)), Ok(Some(1)));
    assert_eq!(next(std::slice::from_ref(&failed)), Ok(None));
    // Two repeats for each game, and then it is left out.
    let faults = vec![host; 6];
    let after: Vec<_> = (0..=6).map(|count| next(&faults[..count])).collect();
    let expected = [Some(0), Some(0), Some(0), Some(1), Some(1), Some(1), None];
    assert_eq!(after, expected.map(Ok));
    assert_eq!(next_game(2, 0, &faults[..1]), Ok(Some(1)));
    assert_eq!(next(&[failed, error]), Err(LadderError::BlockOver));
    assert_eq!(next_game(1, 2, &[]), Err(LadderError::TooFewPlayers));
}

/// Up to 12 authors with a few entries each, and one with many, in any order.
fn some_entries() -> impl Strategy<Value = Vec<Entry>> {
    let counts = (prop::collection::vec(0..4_usize, 0..12), 0..30_usize);
    let given = counts.prop_flat_map(|(mut counts, many)| {
        counts.push(many);
        let given = entries(&counts);
        let results = prop::collection::vec(0..5_usize, given.len());
        (Just(given), results)
    });
    let with_results = given.prop_map(|(mut given, results)| {
        for (one, count) in given.iter_mut().zip(results) {
            one.results = entry("", "", count).results;
        }
        given
    });
    with_results.prop_shuffle()
}

proptest! {
    #[test]
    fn a_round_keeps_the_rules(given in some_entries(), players in 2..6_usize, number in 1..=u64::MAX) {
        let tables = round(players, number, &MASTER, &given).unwrap();

        // The largest number of tables, found in another way: author by author.
        let mut authors: Vec<&str> = given.iter().map(|entry| entry.author.as_str()).collect();
        authors.sort_unstable();
        let fits = |count: usize| {
            let sizes = authors.chunk_by(|a, b| a == b).map(<[&str]>::len);
            sizes.map(|size| size.min(count)).sum::<usize>() >= count * players
        };
        prop_assert!(tables.is_empty() || fits(tables.len()));
        prop_assert!((tables.len() + 1..=given.len()).all(|count| !fits(count)));

        let names: BTreeSet<&String> = tables.iter().flatten().collect();
        prop_assert_eq!(names.len(), tables.len() * players);
        for table in &tables {
            prop_assert_eq!(table.len(), players);
            let met: BTreeSet<&str> = table.iter().map(|name| author(name)).collect();
            prop_assert_eq!(met.len(), players);
        }

        let mut sorted = given.clone();
        sorted.sort_by(|a, b| b.name.cmp(&a.name));
        prop_assert_eq!(round(players, number, &MASTER, &sorted), Ok(tables));
    }

    #[test]
    fn everybody_has_every_seat_once(players in 2..9_usize) {
        let table: Vec<String> = (0..players).map(|i| i.to_string()).collect();
        let games: Vec<Vec<String>> = (0..players).map(|game| seats(&table, game)).collect();
        for seat in 0..players {
            let there: BTreeSet<&String> = games.iter().map(|game| &game[seat]).collect();
            prop_assert_eq!(there.len(), players);
        }
    }
}
