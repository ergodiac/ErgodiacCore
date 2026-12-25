//! Random numbers for games: named streams, their operations and the record of draws.
//!
//! The rule is in `specs/random/README.md`.

use std::collections::BTreeMap;
use std::fmt;

use crate::chacha::Keystream;
use crate::seeds::{Seed, SeedError, stream_key};

/// The name of the algorithm in a replay.
pub const ALGORITHM: &str = "chacha12";

/// The version of the algorithm in a replay.
pub const ALGORITHM_VERSION: u32 = 1;

/// 2^53: the most integers that a range may hold.
const MAX_RANGE: u64 = 1 << 53;

/// 2^53 - 1: the largest bound of `randint`, on either side of zero, and the most items in a list.
const MAX_INTEGER: u64 = MAX_RANGE - 1;

/// Why an operation was refused. A refused operation uses no draws and records nothing.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum RandomError {
    /// A bound of `randint` is below `-(2^53 - 1)` or above `2^53 - 1`.
    BoundTooLarge,
    /// The first bound of `randint` is greater than the second.
    EmptyRange,
    /// The range of `randint` holds more than `2^53` integers.
    RangeTooLarge,
    /// `choice` was given no items.
    NoItems,
    /// `sample` was asked for more items than there are.
    SampleTooLarge,
    /// There are more than `2^53 - 1` items.
    TooManyItems,
}

impl fmt::Display for RandomError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(match self {
            Self::BoundTooLarge => "randint bounds must be from -(2^53 - 1) to 2^53 - 1",
            Self::EmptyRange => "randint needs a <= b",
            Self::RangeTooLarge => "randint allows at most 2^53 different values",
            Self::NoItems => "choice needs at least one item",
            Self::SampleTooLarge => "sample cannot return more items than it is given",
            Self::TooManyItems => "an operation allows at most 2^53 - 1 items",
        })
    }
}

impl std::error::Error for RandomError {}

/// One entry in the record of draws.
#[derive(Clone, Debug, PartialEq)]
pub struct Draw {
    /// The name of the stream.
    pub stream: String,
    /// The operation, with its arguments and its result.
    pub operation: Operation,
}

/// An operation in the record. It holds positions, never the items themselves.
#[derive(Clone, Debug, PartialEq)]
pub enum Operation {
    /// A call of `random`.
    Random {
        /// The number returned.
        value: f64,
    },
    /// A call of `randint`.
    Randint {
        /// The lowest possible value.
        a: i64,
        /// The highest possible value.
        b: i64,
        /// The integer returned.
        value: i64,
    },
    /// A call of `choice`.
    Choice {
        /// The number of items.
        length: usize,
        /// The position chosen.
        value: usize,
    },
    /// A call of `shuffle`. The number of items is the length of `value`.
    Shuffle {
        /// For each new position, the old position of the item now there.
        value: Vec<usize>,
    },
    /// A call of `sample`. The number of items asked for is the length of `value`.
    Sample {
        /// The number of items to choose from.
        length: usize,
        /// The positions chosen, in order.
        value: Vec<usize>,
    },
}

/// The random numbers of one match: every stream, and the record of draws.
pub struct GameRandom {
    game_seed: Seed,
    streams: BTreeMap<String, Keystream>,
    record: Vec<Draw>,
}

impl GameRandom {
    /// Starts the random numbers of a match, with nothing drawn yet.
    pub const fn new(game_seed: Seed) -> Self {
        Self {
            game_seed,
            streams: BTreeMap::new(),
            record: Vec::new(),
        }
    }

    /// Opens a named stream. Opening it again goes on from its last draw.
    ///
    /// # Errors
    ///
    /// [`SeedError::StreamName`] if the name does not match `[a-z0-9_.]{1,64}`.
    pub fn stream(&mut self, name: &str) -> Result<Stream<'_>, SeedError> {
        let key = stream_key(&self.game_seed, name)?;
        let keystream = self
            .streams
            .entry(name.to_owned())
            .or_insert_with(|| Keystream::new(key));
        Ok(Stream {
            name: name.to_owned(),
            keystream,
            record: &mut self.record,
        })
    }

    /// Every operation so far, on any stream, in the order of the calls.
    pub fn record(&self) -> &[Draw] {
        &self.record
    }
}

impl fmt::Debug for GameRandom {
    /// Leaves out the seed and the streams, which would reveal the draws still to come.
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("GameRandom")
            .field("record", &self.record)
            .finish_non_exhaustive()
    }
}

/// One named stream of a match.
pub struct Stream<'a> {
    name: String,
    keystream: &'a mut Keystream,
    record: &'a mut Vec<Draw>,
}

impl Stream<'_> {
    /// A number from 0 up to but not including 1.
    pub fn random(&mut self) -> f64 {
        let value = unit_interval(self.keystream.next_draw());
        self.add(Operation::Random { value });
        value
    }

    /// An integer from `a` to `b`, including both ends.
    ///
    /// # Errors
    ///
    /// The bounds must be from `-(2^53 - 1)` to `2^53 - 1`, with `a <= b` and at most `2^53`
    /// values.
    pub fn randint(&mut self, a: i64, b: i64) -> Result<i64, RandomError> {
        if a.unsigned_abs() > MAX_INTEGER || b.unsigned_abs() > MAX_INTEGER {
            return Err(RandomError::BoundTooLarge);
        }
        if a > b {
            return Err(RandomError::EmptyRange);
        }
        let size = a.abs_diff(b) + 1;
        if size > MAX_RANGE {
            return Err(RandomError::RangeTooLarge);
        }
        // The sum is at most `b`, so it cannot wrap.
        let value = a.wrapping_add_unsigned(self.below(size));
        self.add(Operation::Randint { a, b, value });
        Ok(value)
    }

    /// One of the items.
    ///
    /// # Errors
    ///
    /// [`RandomError::NoItems`] if there are none, or [`RandomError::TooManyItems`].
    pub fn choice<'t, T>(&mut self, items: &'t [T]) -> Result<&'t T, RandomError> {
        let length = checked_length(items)?;
        if length == 0 {
            return Err(RandomError::NoItems);
        }
        let value = self.position_below(length);
        self.add(Operation::Choice { length, value });
        Ok(&items[value])
    }

    /// Puts the items in a random order.
    ///
    /// # Errors
    ///
    /// [`RandomError::TooManyItems`].
    pub fn shuffle<T>(&mut self, items: &mut [T]) -> Result<(), RandomError> {
        let mut value: Vec<usize> = (0..checked_length(items)?).collect();
        for i in (1..items.len()).rev() {
            let other = self.position_below(i + 1);
            items.swap(i, other);
            value.swap(i, other);
        }
        self.add(Operation::Shuffle { value });
        Ok(())
    }

    /// Copies of `k` different items, in random order. The items given do not move.
    ///
    /// # Errors
    ///
    /// [`RandomError::SampleTooLarge`] if `k` is more than the number of items, or
    /// [`RandomError::TooManyItems`].
    pub fn sample<T: Clone>(&mut self, items: &[T], k: usize) -> Result<Vec<T>, RandomError> {
        let length = checked_length(items)?;
        if k > length {
            return Err(RandomError::SampleTooLarge);
        }
        let mut value: Vec<usize> = (0..length).collect();
        for i in 0..k {
            value.swap(i, i + self.position_below(length - i));
        }
        value.truncate(k);
        let chosen = value
            .iter()
            .map(|&position| items[position].clone())
            .collect();
        self.add(Operation::Sample { length, value });
        Ok(chosen)
    }

    fn add(&mut self, operation: Operation) {
        self.record.push(Draw {
            stream: self.name.clone(),
            operation,
        });
    }

    fn below(&mut self, n: u64) -> u64 {
        below(n, || self.keystream.next_draw())
    }

    #[expect(
        clippy::cast_possible_truncation,
        reason = "the result is below a usize"
    )]
    fn position_below(&mut self, length: usize) -> usize {
        self.below(length as u64) as usize
    }
}

impl fmt::Debug for Stream<'_> {
    /// Hides the state, which would reveal the draws still to come.
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str("Stream(hidden)")
    }
}

fn checked_length<T>(items: &[T]) -> Result<usize, RandomError> {
    if items.len() as u64 > MAX_INTEGER {
        return Err(RandomError::TooManyItems);
    }
    Ok(items.len())
}

/// `(draw >> 11) * 2^-53`. Every step is exact, because the integer has 53 bits.
pub(crate) fn unit_interval(draw: u64) -> f64 {
    #[expect(
        clippy::cast_precision_loss,
        reason = "an integer below 2^53 converts exactly"
    )]
    let (integer, scale) = ((draw >> 11) as f64, MAX_RANGE as f64);
    integer / scale
}

/// An integer from 0 to n - 1, each equally likely. The callers ensure `1 <= n <= 2^53`.
pub(crate) fn below(n: u64, mut next_draw: impl FnMut() -> u64) -> u64 {
    // 2^64 mod n, without needing 65 bits.
    let excess = n.wrapping_neg() % n;
    loop {
        let x = next_draw();
        // x < 2^64 - excess, rearranged to fit in 64 bits when `excess` is 0.
        if x <= u64::MAX - excess {
            return x % n;
        }
    }
}
