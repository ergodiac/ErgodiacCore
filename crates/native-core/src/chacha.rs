//! The `ChaCha` keystream, read as unsigned 64-bit draws.

use crate::seeds::Seed;

/// "expand 32-byte k", as little-endian words.
const CONSTANTS: [u32; 4] = [0x6170_7865, 0x3320_646e, 0x7962_2d32, 0x6b20_6574];

/// Ergodiac uses `ChaCha12`: 12 rounds, which are 6 double rounds.
const DOUBLE_ROUNDS: usize = 6;

/// The number of 64-bit draws in one block of sixteen 32-bit words.
const DRAWS_PER_BLOCK: usize = 8;

fn quarter_round(state: &mut [u32; 16], a: usize, b: usize, c: usize, d: usize) {
    state[a] = state[a].wrapping_add(state[b]);
    state[d] = (state[d] ^ state[a]).rotate_left(16);
    state[c] = state[c].wrapping_add(state[d]);
    state[b] = (state[b] ^ state[c]).rotate_left(12);
    state[a] = state[a].wrapping_add(state[b]);
    state[d] = (state[d] ^ state[a]).rotate_left(8);
    state[c] = state[c].wrapping_add(state[d]);
    state[b] = (state[b] ^ state[c]).rotate_left(7);
}

/// The block function of RFC 8439, section 2.3, with a chosen number of double rounds.
///
/// `tail` is words 12 to 15 of the state.
pub(crate) fn block(key: &Seed, tail: [u32; 4], double_rounds: usize) -> [u32; 16] {
    let mut initial = [0; 16];
    initial[..4].copy_from_slice(&CONSTANTS);
    let (key_words, _) = key.as_bytes().as_chunks::<4>();
    for (word, bytes) in initial[4..12].iter_mut().zip(key_words) {
        *word = u32::from_le_bytes(*bytes);
    }
    initial[12..].copy_from_slice(&tail);

    let mut state = initial;
    for _ in 0..double_rounds {
        quarter_round(&mut state, 0, 4, 8, 12);
        quarter_round(&mut state, 1, 5, 9, 13);
        quarter_round(&mut state, 2, 6, 10, 14);
        quarter_round(&mut state, 3, 7, 11, 15);
        quarter_round(&mut state, 0, 5, 10, 15);
        quarter_round(&mut state, 1, 6, 11, 12);
        quarter_round(&mut state, 2, 7, 8, 13);
        quarter_round(&mut state, 3, 4, 9, 14);
    }
    for (word, start) in state.iter_mut().zip(initial) {
        *word = word.wrapping_add(start);
    }
    state
}

/// Words 12 to 15 for a block number: 64 bits with the low word first, then zeros.
pub(crate) fn tail(number: u64) -> [u32; 4] {
    [(number & 0xffff_ffff) as u32, (number >> 32) as u32, 0, 0]
}

/// The draws of one stream, in order.
pub(crate) struct Keystream {
    key: Seed,
    next_block: u64,
    draws: [u64; DRAWS_PER_BLOCK],
    used: usize,
}

impl Keystream {
    pub(crate) const fn new(key: Seed) -> Self {
        Self {
            key,
            next_block: 0,
            draws: [0; DRAWS_PER_BLOCK],
            used: DRAWS_PER_BLOCK,
        }
    }

    pub(crate) fn next_draw(&mut self) -> u64 {
        if self.used == DRAWS_PER_BLOCK {
            let words = block(&self.key, tail(self.next_block), DOUBLE_ROUNDS);
            let (pairs, _) = words.as_chunks::<2>();
            for (draw, [low, high]) in self.draws.iter_mut().zip(pairs) {
                *draw = u64::from(*high) << 32 | u64::from(*low);
            }
            // Wrapping would need 2^64 blocks, which no program can reach.
            self.next_block = self.next_block.wrapping_add(1);
            self.used = 0;
        }
        let draw = self.draws[self.used];
        self.used += 1;
        draw
    }
}
