//! Tests of seeds and random numbers against `specs/random/README.md` and `vectors.json`.

use proptest::prelude::*;
use serde_json::{Value, json};

use crate::chacha::{Keystream, block, tail};
use crate::random::unit_interval;
use crate::random::{
    ALGORITHM, ALGORITHM_VERSION, Draw, GameRandom, Operation, RandomError, Stream, below,
};
use crate::seeds::{Seed, SeedError, bot_seed, game_seed, stream_key, to_hex};

/// The largest bound of `randint`.
const LIMIT: i64 = (1 << 53) - 1;

fn vectors() -> Value {
    serde_json::from_str(include_str!("../../../specs/random/vectors.json")).unwrap()
}

fn text(value: &Value) -> &str {
    value.as_str().unwrap()
}

fn seed(value: &Value) -> Seed {
    Seed::from_hex(text(value)).unwrap()
}

fn matches(vectors: &Value) -> &[Value] {
    let matches = vectors["matches"].as_array().unwrap();
    assert_ne!(matches.len(), 0);
    matches
}

fn items(length: usize) -> Vec<usize> {
    (0..length).collect()
}

/// A match with a fixed seed that does not come from the vectors.
fn sample_match() -> GameRandom {
    GameRandom::new(Seed::from_bytes([7; 32]))
}

/// The entry as a replay stores it.
fn entry(draw: &Draw) -> Value {
    let (op, args, value) = match &draw.operation {
        Operation::Random { value } => ("random", json!([]), json!(value)),
        Operation::Randint { a, b, value } => ("randint", json!([a, b]), json!(value)),
        Operation::Choice { length, value } => ("choice", json!([length]), json!(value)),
        Operation::Shuffle { value } => ("shuffle", json!([value.len()]), json!(value)),
        Operation::Sample { length, value } => {
            ("sample", json!([length, value.len()]), json!(value))
        }
    };
    json!({"stream": draw.stream, "op": op, "args": args, "value": value})
}

/// An entry on the stream `deck`.
fn on_deck(operation: Operation) -> Draw {
    Draw {
        stream: "deck".to_owned(),
        operation,
    }
}

/// Calls the operation that a vector names, on items that are their own positions.
fn call(stream: &mut Stream<'_>, operation: &Value) -> Value {
    let args: Vec<i64> = operation["args"]
        .as_array()
        .unwrap()
        .iter()
        .map(|arg| arg.as_i64().unwrap())
        .collect();
    let length = || usize::try_from(args[0]).unwrap();
    match text(&operation["op"]) {
        "random" => json!(stream.random()),
        "randint" => json!(stream.randint(args[0], args[1]).unwrap()),
        "choice" => json!(stream.choice(&items(length())).unwrap()),
        "shuffle" => {
            let mut shuffled = items(length());
            stream.shuffle(&mut shuffled).unwrap();
            json!(shuffled)
        }
        "sample" => {
            let k = usize::try_from(args[1]).unwrap();
            json!(stream.sample(&items(length()), k).unwrap())
        }
        other => panic!("unknown operation in the vectors: {other}"),
    }
}

#[test]
fn algorithm_name_and_version_match_the_vectors() {
    let vectors = vectors();
    assert_eq!(vectors["algorithm"], ALGORITHM);
    assert_eq!(vectors["algorithm_version"], ALGORITHM_VERSION);
}

#[test]
fn chacha20_block_matches_rfc_8439() {
    let example = &vectors()["chacha20_rfc8439_block"];
    let words: Vec<u32> = example["words_12_to_15"]
        .as_array()
        .unwrap()
        .iter()
        .map(|word| u32::try_from(word.as_u64().unwrap()).unwrap())
        .collect();
    let output = block(&seed(&example["key"]), words.try_into().unwrap(), 10);
    assert_eq!(
        to_hex(output.into_iter().flat_map(u32::to_le_bytes)),
        text(&example["output"])
    );
}

#[test]
fn zero_key_keystream_matches_the_vectors() {
    let vectors = vectors();
    let expected = text(&vectors["keystream_zero_key"]);
    let mut keystream = Keystream::new(Seed::from_bytes([0; 32]));
    let draws = (0..expected.len() / 16).map(|_| keystream.next_draw());
    let actual = to_hex(draws.flat_map(u64::to_le_bytes));
    assert_eq!(actual, expected);
}

#[test]
fn block_number_has_its_low_word_first() {
    assert_eq!(
        tail(0x0123_4567_89ab_cdef),
        [0x89ab_cdef, 0x0123_4567, 0, 0]
    );
}

#[test]
fn derived_seeds_match_the_vectors() {
    for expected in matches(&vectors()) {
        let master = seed(&expected["master_seed"]);
        let game = game_seed(&master);
        assert_eq!(game.to_hex(), text(&expected["game_seed"]));
        for (seat, bot) in expected["bot_seeds"].as_object().unwrap() {
            assert_eq!(bot_seed(&master, seat.parse().unwrap()).to_hex(), text(bot));
        }
        let key = stream_key(&game, text(&expected["stream"])).unwrap();
        assert_eq!(key.to_hex(), text(&expected["stream_key"]));
    }
}

#[test]
fn first_draws_match_the_vectors() {
    for expected in matches(&vectors()) {
        let mut keystream = Keystream::new(seed(&expected["stream_key"]));
        for draw in expected["first_draws"].as_array().unwrap() {
            assert_eq!(keystream.next_draw().to_string(), text(draw));
        }
    }
}

#[test]
fn operations_and_their_record_match_the_vectors() {
    for expected in matches(&vectors()) {
        let mut random = GameRandom::new(seed(&expected["game_seed"]));
        let operations = expected["operations"].as_array().unwrap();
        for operation in operations {
            let mut stream = random.stream(text(&operation["stream"])).unwrap();
            assert_eq!(
                call(&mut stream, operation),
                operation["value"],
                "{operation}"
            );
        }
        let record: Vec<Value> = random.record().iter().map(entry).collect();
        assert_eq!(&record, operations);
    }
}

#[test]
fn rejected_first_draw_matches_the_vectors() {
    let vectors = vectors();
    let expected = &vectors["rejection"];
    let game = seed(&expected["game_seed"]);
    let name = text(&expected["stream"]);
    let (a, b) = (
        expected["args"][0].as_i64().unwrap(),
        expected["args"][1].as_i64().unwrap(),
    );

    let mut keystream = Keystream::new(stream_key(&game, name).unwrap());
    let first = keystream.next_draw();
    assert_eq!(first.to_string(), text(&expected["first_draw"]));
    let size = u128::from(a.abs_diff(b)) + 1;
    assert!(
        u128::from(first) >= (1 << 64) - (1 << 64) % size,
        "the first draw is not rejected"
    );

    let mut random = GameRandom::new(game);
    let value = random.stream(name).unwrap().randint(a, b).unwrap();
    assert_eq!(expected["value"], value);
    let draw = Draw {
        stream: name.to_owned(),
        operation: Operation::Randint { a, b, value },
    };
    assert_eq!(random.record(), [draw]);
}

#[test]
fn record_names_the_stream_of_each_draw_in_call_order() {
    let mut random = sample_match();
    for name in ["deck", "dice", "deck"] {
        random.stream(name).unwrap().random();
    }
    let names: Vec<&str> = random
        .record()
        .iter()
        .map(|draw| draw.stream.as_str())
        .collect();
    assert_eq!(names, ["deck", "dice", "deck"]);
}

#[test]
fn below_draws_again_at_the_limit() {
    // 2^64 mod 3 is 1, so only the largest draw is refused.
    let mut draws = [u64::MAX, u64::MAX, u64::MAX - 1].into_iter();
    assert_eq!(below(3, || draws.next().unwrap()), (u64::MAX - 1) % 3);
    assert_eq!(draws.next(), None);

    // 2^64 mod (2^53 - 1) is 2^11, so the largest 2^11 draws are refused.
    let n = (1 << 53) - 1;
    let limit = u64::MAX - (1 << 11) + 1;
    let mut draws = [limit, limit - 1].into_iter();
    assert_eq!(below(n, || draws.next().unwrap()), n - 1);
    assert_eq!(draws.next(), None);
}

#[test]
fn below_a_power_of_two_accepts_every_draw() {
    assert_eq!(below(1, || u64::MAX), 0);
    assert_eq!(below(1 << 53, || u64::MAX), (1 << 53) - 1);
}

#[test]
fn random_stays_below_one() {
    assert_eq!(unit_interval(0), 0.0);
    assert_eq!(unit_interval((1 << 11) - 1), 0.0);
    assert_eq!(unit_interval(u64::MAX), 1.0 - f64::EPSILON / 2.0);
}

#[test]
fn wrong_arguments_are_errors_that_use_no_draws() {
    let mut random = sample_match();
    let mut stream = random.stream("deck").unwrap();
    for (a, b, error) in [
        (-LIMIT - 1, 0, RandomError::BoundTooLarge),
        (0, LIMIT + 1, RandomError::BoundTooLarge),
        (i64::MIN, i64::MAX, RandomError::BoundTooLarge),
        (2, 1, RandomError::EmptyRange),
        (LIMIT, -LIMIT, RandomError::EmptyRange),
        (-1, LIMIT, RandomError::RangeTooLarge),
        (-LIMIT, 1, RandomError::RangeTooLarge),
        (-LIMIT, LIMIT, RandomError::RangeTooLarge),
    ] {
        assert_eq!(stream.randint(a, b), Err(error), "randint({a}, {b})");
    }
    assert_eq!(stream.choice::<u8>(&[]), Err(RandomError::NoItems));
    assert_eq!(stream.sample(&[1, 2], 3), Err(RandomError::SampleTooLarge));
    assert_eq!(
        stream.sample::<u8>(&[], 1),
        Err(RandomError::SampleTooLarge)
    );
    // Items of no size: the only way to have this many.
    #[cfg(target_pointer_width = "64")]
    {
        let mut units = vec![(); 1 << 53];
        assert_eq!(stream.choice(&units), Err(RandomError::TooManyItems));
        assert_eq!(stream.shuffle(&mut units), Err(RandomError::TooManyItems));
        assert_eq!(stream.sample(&units, 1), Err(RandomError::TooManyItems));
        units.pop();
        assert_eq!(
            sample_match().stream("deck").unwrap().choice(&units),
            Ok(&())
        );
    }

    let after_errors = stream.random();
    assert_eq!(
        random.record(),
        [on_deck(Operation::Random {
            value: after_errors
        })]
    );
    let untouched = sample_match().stream("deck").unwrap().random();
    assert_eq!(after_errors.to_bits(), untouched.to_bits());
}

#[test]
fn randint_accepts_the_largest_bounds_and_ranges() {
    let mut random = sample_match();
    let mut stream = random.stream("dice").unwrap();
    assert_eq!(stream.randint(LIMIT, LIMIT), Ok(LIMIT));
    assert_eq!(stream.randint(-LIMIT, -LIMIT), Ok(-LIMIT));
    assert!(stream.randint(0, LIMIT).unwrap() >= 0);
    assert!(stream.randint(-LIMIT, 0).unwrap() <= 0);
}

#[test]
fn empty_shuffle_and_sample_are_recorded_and_use_no_draws() {
    let mut random = sample_match();
    let mut stream = random.stream("deck").unwrap();
    stream.shuffle::<u8>(&mut []).unwrap();
    assert_eq!(stream.sample::<u8>(&[], 0), Ok(vec![]));
    let value = stream.random();
    let empty = [
        on_deck(Operation::Shuffle { value: vec![] }),
        on_deck(Operation::Sample {
            length: 0,
            value: vec![],
        }),
        on_deck(Operation::Random { value }),
    ];
    assert_eq!(random.record(), empty);
    let untouched = sample_match().stream("deck").unwrap().random();
    assert_eq!(value.to_bits(), untouched.to_bits());
}

#[test]
fn seeds_must_be_64_lower_case_hexadecimal_digits() {
    let good = "0f".repeat(32);
    assert_eq!(Seed::from_hex(&good).unwrap().to_hex(), good);
    for bad in [
        String::new(),
        "0f".repeat(31),
        "0f".repeat(33),
        good[1..].to_owned(),
        "0F".repeat(32),
        "0g".repeat(32),
        "é".repeat(32),
    ] {
        assert_eq!(Seed::from_hex(&bad), Err(SeedError::NotHex), "{bad}");
    }
}

#[test]
fn stream_names_must_match_the_pattern() {
    let game = Seed::from_bytes([7; 32]);
    let longest = "a".repeat(64);
    for good in ["a", "0", "_", ".", "deck.main_2", &longest] {
        assert!(stream_key(&game, good).is_ok(), "{good}");
    }
    let too_long = "a".repeat(65);
    for bad in [
        "", "Deck", "de ck", "deck-1", "deck\n", "é", "deck/1", &too_long,
    ] {
        assert_eq!(stream_key(&game, bad), Err(SeedError::StreamName), "{bad}");
        assert_eq!(
            sample_match().stream(bad).err(),
            Some(SeedError::StreamName),
            "{bad}"
        );
    }
}

#[test]
fn debug_forms_hide_secrets() {
    let mut random = sample_match();
    assert_eq!(format!("{:?}", Seed::from_bytes([7; 32])), "Seed(hidden)");
    assert_eq!(
        format!("{:?}", random.stream("deck").unwrap()),
        "Stream(hidden)"
    );
    assert_eq!(format!("{random:?}"), "GameRandom { record: [], .. }");
}

proptest! {
    #[test]
    fn below_stays_in_range(n in 1..=1_u64 << 53, key: [u8; 32]) {
        let mut keystream = Keystream::new(Seed::from_bytes(key));
        prop_assert!(below(n, || keystream.next_draw()) < n);
    }

    #[test]
    fn randint_stays_in_range(key: [u8; 32], a in -LIMIT..=LIMIT, size in 0..=LIMIT) {
        let b = (a + size).min(LIMIT);
        let mut random = GameRandom::new(Seed::from_bytes(key));
        let value = random.stream("dice").unwrap().randint(a, b).unwrap();
        prop_assert!((a..=b).contains(&value));
    }

    #[test]
    fn shuffle_keeps_every_item_and_records_where_it_was(key: [u8; 32], given: Vec<u8>) {
        let mut random = GameRandom::new(Seed::from_bytes(key));
        let mut shuffled = given.clone();
        random.stream("deck").unwrap().shuffle(&mut shuffled).unwrap();
        let [Draw { operation: Operation::Shuffle { value }, .. }] = random.record() else { panic!("expected one shuffle") };
        let rebuilt: Vec<u8> = value.iter().map(|&position| given[position]).collect();
        prop_assert_eq!(rebuilt, shuffled);
        let mut positions = value.clone();
        positions.sort_unstable();
        prop_assert_eq!(positions, items(given.len()));
    }

    #[test]
    fn sample_gives_different_positions(key: [u8; 32], length in 0..80_usize, part in 0..=80_usize) {
        let k = part.min(length);
        let mut random = GameRandom::new(Seed::from_bytes(key));
        let mut chosen = random.stream("deck").unwrap().sample(&items(length), k).unwrap();
        prop_assert_eq!(random.record(), [on_deck(Operation::Sample { length, value: chosen.clone() })]);
        prop_assert!(chosen.iter().all(|&position| position < length));
        chosen.sort_unstable();
        chosen.dedup();
        prop_assert_eq!(chosen.len(), k);
    }

    #[test]
    fn streams_do_not_affect_each_other(key: [u8; 32], others in 0..20_usize) {
        let mut alone = GameRandom::new(Seed::from_bytes(key));
        let mut mixed = GameRandom::new(Seed::from_bytes(key));
        for _ in 0..10 {
            for _ in 0..others {
                mixed.stream("dice").unwrap().random();
            }
            prop_assert_eq!(
                alone.stream("deck").unwrap().randint(1, 1000),
                mixed.stream("deck").unwrap().randint(1, 1000)
            );
        }
    }
}
