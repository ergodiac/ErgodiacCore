//! Tests of the leaderboard and of pauses against `specs/ladder/README.md`.

use proptest::prelude::*;

use super::tests::{block, some_results};
use super::{Entry, GameResult, LadderError, Settings, Status, leaderboard, must_pause};

fn entry(name: &str, results: Vec<GameResult>) -> Entry {
    Entry {
        name: name.to_owned(),
        author: format!("author of {name}"),
        version: "new".to_owned(),
        status: Status::Active,
        results,
    }
}

#[test]
fn leaderboard_has_equal_ratings_by_name_and_leaves_out_who_is_gone() {
    let mut paused = entry("a", block(1, "old", &[1.0]));
    paused.status = Status::Paused;
    let mut gone = entry("z", block(1, "new", &[3.0]));
    gone.status = Status::Gone;
    let entries = [
        entry("é", block(1, "new", &[1.0])),
        gone,
        paused,
        entry("z", block(1, "new", &[2.0; 80])),
        entry("Z", block(1, "new", &[1.0; 79])),
        entry("none", vec![]),
    ];
    let lines = leaderboard(4, &Settings::default(), &entries).unwrap();
    let seen: Vec<_> = lines
        .iter()
        .map(|line| (line.name.as_str(), line.place, line.best, line.worst))
        .collect();
    // With one block each, every range is as wide as it can be.
    assert_eq!(
        seen,
        [
            ("z", 1, 1, 4),
            ("Z", 2, 1, 4),
            ("a", 2, 1, 4),
            ("é", 2, 1, 4)
        ]
    );
    let provisional: Vec<bool> = lines.iter().map(|line| line.provisional).collect();
    assert_eq!(provisional, [false, true, true, true]);
    assert_eq!((lines[2].results, lines[2].current_results), (1, 0));
    assert!(lines[2].paused && !lines[1].paused);
}

#[test]
fn ranges_that_do_not_overlap_fix_the_places() {
    let always = |name, points| {
        let blocks = (1..=2).flat_map(|number| block(number, "new", &[points; 4]));
        entry(name, blocks.collect())
    };
    let entries = [always("c", 0.0), always("a", 3.0), always("b", 3.0)];
    let lines = leaderboard(4, &Settings::default(), &entries).unwrap();
    let places: Vec<_> = lines.iter().map(|l| (l.place, l.best, l.worst)).collect();
    assert_eq!(places, [(1, 1, 2), (1, 1, 2), (3, 3, 3)]);
}

#[test]
fn entries_that_always_win_share_the_first_place() {
    // Their old results have different weights: 1, 40 / 43 and 40 / 140.
    let winner = |name, old| {
        let played = (0..old).flat_map(|i| block(i / 4, "old", &[3.0]));
        entry(name, played.chain(block(99, "new", &[3.0; 4])).collect())
    };
    let entries = [winner("a", 8), winner("b", 43), winner("c", 140)];
    let lines = leaderboard(4, &Settings::default(), &entries).unwrap();
    let places: Vec<_> = lines.iter().map(|l| (l.place, l.best, l.worst)).collect();
    assert_eq!(places, [(1, 1, 3); 3]);
}

#[test]
fn two_entries_with_one_name_are_refused() {
    let entries = [entry("a", vec![]), entry("a", vec![])];
    let found = leaderboard(4, &Settings::default(), &entries);
    assert_eq!(found, Err(LadderError::SameName));
}

#[test]
fn failed_starts_pause_an_entry() {
    let pause = |failed: &[bool]| must_pause(&Settings::default(), failed);
    assert!(!pause(&[]));
    assert!(!pause(&[true, true]));
    assert!(pause(&[true, true, true]));
    assert!(pause(&[false, true, true, true]));
    assert!(!pause(&[true, true, true, false]));
    // Five failed starts, never three in a row, with so many good ones at the start and the end.
    let five = |before, after| {
        let mut all = vec![false; before];
        all.extend([true, true, false, true, true, false, true]);
        all.extend(vec![false; after]);
        pause(&all)
    };
    assert!(five(0, 0) && five(100, 0) && five(0, 13));
    assert!(!five(0, 14));
    assert!(!pause(&[true, true, false, true, true]));
}

proptest! {
    #[test]
    fn places_fit_the_ranges_in_any_order(
        (given, mixed) in prop::collection::vec(some_results(), 0..12).prop_flat_map(|all| {
            let named = all.into_iter().enumerate().map(|(i, results)| entry(&format!("bot {i}"), results));
            let given: Vec<Entry> = named.collect();
            (Just(given.clone()), Just(given).prop_shuffle())
        }),
        old_games in 1..20_usize,
    ) {
        let settings = Settings { old_games, ..Settings::default() };
        let lines = leaderboard(4, &settings, &given).unwrap();
        prop_assert_eq!(&leaderboard(4, &settings, &mixed).unwrap(), &lines);
        for line in &lines {
            prop_assert!(line.rating.low <= line.rating.value && line.rating.value <= line.rating.high);
            prop_assert!(line.best <= line.place && line.place <= line.worst);
        }
    }
}
