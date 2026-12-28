//! Tests of points and ratings against `specs/ladder/README.md`.

use proptest::prelude::*;

use super::{Ending, GameResult, LadderError, Rating, game_points, points, ranks, rating};

/// One result for each number of points, all in one block.
pub(super) fn block(number: u64, version: &str, points: &[f64]) -> Vec<GameResult> {
    let result = |&points| GameResult {
        block: number,
        version: version.to_owned(),
        points,
    };
    points.iter().map(result).collect()
}

#[test]
fn points_are_those_of_the_table_in_the_rules() {
    assert_eq!(points(&[1, 2, 3, 4]), Ok(vec![3.0, 2.0, 1.0, 0.0]));
    assert_eq!(points(&[1, 2, 2, 4]), Ok(vec![3.0, 1.5, 1.5, 0.0]));
    assert_eq!(points(&[1, 2, 3, 3]), Ok(vec![3.0, 2.0, 0.5, 0.5]));
    assert_eq!(points(&[1, 1, 1, 1]), Ok(vec![1.5; 4]));
    assert_eq!(points(&[4, 1, 3, 2]), Ok(vec![0.0, 3.0, 1.0, 2.0]));
}

#[test]
fn wrong_ranks_are_refused() {
    for wrong in [[0, 1, 2], [1, 2, 2 + 2], [1, 1, 2], [2, 2, 2]] {
        assert_eq!(points(&wrong), Err(LadderError::WrongRanks), "{wrong:?}");
    }
    assert_eq!(points(&[1]), Err(LadderError::TooFewPlayers));
    assert_eq!(points(&[]), Err(LadderError::TooFewPlayers));
}

#[test]
fn ranks_follow_from_scores() {
    assert_eq!(ranks(&[2.0, 5.0, 2.0], false), Ok(vec![1, 3, 1]));
    assert_eq!(ranks(&[2.0, 5.0, 2.0], true), Ok(vec![2, 1, 2]));
    assert_eq!(ranks(&[2.0, f64::NAN], true), Err(LadderError::WrongScore));
}

#[test]
fn who_gets_a_result_depends_on_the_ending() {
    let given = |ending| game_points(3, &ending);
    assert_eq!(
        given(Ending::Completed(vec![2, 1, 3])),
        Ok(vec![Some(1.0), Some(2.0), Some(0.0)])
    );
    assert_eq!(
        given(Ending::DidNotStart(vec![2, 0])),
        Ok(vec![Some(0.0), None, Some(0.0)])
    );
    assert_eq!(given(Ending::GameError), Ok(vec![None; 3]));
    assert_eq!(given(Ending::HostFault), Ok(vec![None; 3]));
    assert_eq!(
        given(Ending::DidNotStart(vec![3])),
        Err(LadderError::WrongSeat)
    );
    assert_eq!(
        given(Ending::Completed(vec![1, 2])),
        Err(LadderError::WrongRanks)
    );
}

#[test]
fn rating_is_that_of_the_example_in_the_rules() {
    let mut results = block(1, "old", &[0.0, 1.0, 0.0, 1.0]);
    results.extend(block(2, "new", &[3.0, 2.0, 3.0, 1.0]));
    let Rating { value, low, high } = rating(4, 2, "new", &results).unwrap().unwrap();
    assert_eq!(
        [value, low, high].map(|number| format!("{number:.4}")),
        ["1.6667", "0.1422", "3.0000"]
    );
}

#[test]
fn range_is_exact_where_every_step_is() {
    // The differences are 2 and -2, so the error is sqrt(8 * 2 / 1) / 4 = 1.
    let mut results = block(9, "new", &[3.0, 3.0]);
    results.extend(block(4, "new", &[1.0, 1.0]));
    let expected = Rating {
        value: 2.0,
        low: 2.0 - 1.96,
        high: 2.0 + 1.96,
    };
    assert_eq!(rating(8, 40, "new", &results), Ok(Some(expected)));
}

#[test]
fn one_block_has_no_range_and_no_block_has_no_rating() {
    let expected = Rating {
        value: 2.5,
        low: 0.0,
        high: 3.0,
    };
    let results = block(7, "new", &[3.0, 2.0]);
    assert_eq!(rating(4, 40, "new", &results), Ok(Some(expected)));
    assert_eq!(rating(4, 40, "new", &[]), Ok(None));
}

#[test]
fn old_results_weigh_less_only_above_the_limit() {
    let mut results = block(1, "old", &[0.0, 0.0]);
    results.extend(block(2, "new", &[2.0, 2.0]));
    let value = |old_games, current| {
        let found = rating(4, old_games, current, &results).unwrap();
        found.map(|rating| rating.value)
    };
    assert_eq!(value(2, "new"), Some(1.0));
    assert_eq!(value(1, "new"), Some(4.0 / 3.0));
    // Going back to the earlier version makes the other one old.
    assert_eq!(value(1, "old"), Some(2.0 / 3.0));
}

#[test]
fn wrong_input_for_a_rating_is_refused() {
    for wrong in [-0.5, 3.5, f64::NAN, f64::INFINITY] {
        let results = block(1, "new", &[wrong]);
        assert_eq!(
            rating(4, 40, "new", &results),
            Err(LadderError::WrongPoints)
        );
    }
    assert_eq!(rating(1, 40, "new", &[]), Err(LadderError::TooFewPlayers));
    assert_eq!(rating(4, 0, "new", &[]), Err(LadderError::NoOldGames));
}

/// Results at tables of four, some of them of an old version.
pub(super) fn some_results() -> impl Strategy<Value = Vec<GameResult>> {
    let one = (0..12_u64, any::<bool>(), 0..=6_u8).prop_map(|(block, old, halves)| GameResult {
        block,
        version: if old { "old" } else { "new" }.to_owned(),
        points: f64::from(halves) / 2.0,
    });
    prop::collection::vec(one, 0..40)
}

proptest! {
    #[test]
    fn a_game_gives_the_same_sum_whatever_the_ranks(scores in prop::collection::vec(0..5_u8, 2..9)) {
        let scores: Vec<f64> = scores.into_iter().map(f64::from).collect();
        let given = points(&ranks(&scores, true).unwrap()).unwrap();
        let places = u32::try_from(scores.len()).unwrap();
        prop_assert_eq!(Some(given.iter().sum()), Some(f64::from(places * (places - 1) / 2)));
    }

    #[test]
    fn order_of_the_blocks_does_not_matter(results in some_results(), old_games in 1..20_usize) {
        let mut sorted = results.clone();
        sorted.sort_by_key(|result| std::cmp::Reverse(result.block));
        prop_assert_eq!(rating(4, old_games, "new", &sorted), rating(4, old_games, "new", &results));
    }

    #[test]
    fn rating_is_within_its_range(results in some_results(), old_games in 1..20_usize) {
        if let Some(Rating { value, low, high }) = rating(4, old_games, "new", &results).unwrap() {
            prop_assert!(0.0 <= low && low <= value && value <= high && high <= 3.0);
        }
    }

    #[test]
    fn who_always_gets_the_same_points_is_rated_with_them(
        halves in 0..=6_u8,
        old in 0..300_u64,
        new in 0..300_u64,
        old_games in 1..100_usize,
    ) {
        prop_assume!(old + new > 0);
        let points = f64::from(halves) / 2.0;
        // Blocks of four, and the block in the middle can have results of both versions.
        let results = (0..old + new).flat_map(|i| {
            block(i / 4, if i < old { "old" } else { "new" }, &[points])
        });
        let results: Vec<GameResult> = results.collect();
        let found = rating(4, old_games, "new", &results).unwrap();
        prop_assert_eq!(found.map(|rating| rating.value), Some(points));
    }
}
