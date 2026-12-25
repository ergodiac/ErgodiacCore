//! Seeds: how every seed in a match comes from the master seed.
//!
//! The rule is in `specs/random/README.md`.

use std::fmt;

use hmac::{Hmac, KeyInit, Mac};
use sha2::Sha256;

/// The longest name that a stream may have.
const MAX_NAME_LENGTH: usize = 64;

/// The block size of SHA-256 in bytes. HMAC pads a shorter key with zeros to this length.
const HMAC_BLOCK: usize = 64;

/// Why a seed or a stream name was refused.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum SeedError {
    /// The text is not 64 lower-case hexadecimal digits.
    NotHex,
    /// The stream name does not match `[a-z0-9_.]{1,64}`.
    StreamName,
}

impl fmt::Display for SeedError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(match self {
            Self::NotHex => "a seed is written as 64 lower-case hexadecimal digits",
            Self::StreamName => "a stream name must match [a-z0-9_.]{1,64}",
        })
    }
}

impl std::error::Error for SeedError {}

/// Thirty-two secret bytes: a master, game or bot seed, or a stream key.
///
/// The debug form hides the value, so that a log cannot reveal it by accident.
#[derive(Clone, PartialEq, Eq)]
pub struct Seed([u8; 32]);

impl Seed {
    /// Wraps the bytes of a seed.
    pub const fn from_bytes(bytes: [u8; 32]) -> Self {
        Self(bytes)
    }

    /// Reads a seed from its written form.
    ///
    /// # Errors
    ///
    /// [`SeedError::NotHex`] if the text is not 64 lower-case hexadecimal digits.
    pub fn from_hex(text: &str) -> Result<Self, SeedError> {
        let (pairs, rest) = text.as_bytes().as_chunks::<2>();
        if pairs.len() != 32 || !rest.is_empty() {
            return Err(SeedError::NotHex);
        }
        let mut bytes = [0; 32];
        for (byte, [high, low]) in bytes.iter_mut().zip(pairs) {
            *byte = hex_value(*high)? << 4 | hex_value(*low)?;
        }
        Ok(Self(bytes))
    }

    /// Writes the seed as 64 lower-case hexadecimal digits.
    pub fn to_hex(&self) -> String {
        to_hex(self.0)
    }

    /// The bytes of the seed.
    pub const fn as_bytes(&self) -> &[u8; 32] {
        &self.0
    }

    /// `HMAC-SHA-256(self, label)`.
    fn derive(&self, label: &str) -> Self {
        // Padding here gives a key of exactly one block, for which `new` cannot fail.
        let mut key = [0; HMAC_BLOCK];
        key[..32].copy_from_slice(&self.0);
        let mut mac = Hmac::<Sha256>::new(&key.into());
        mac.update(label.as_bytes());
        Self(mac.finalize().into_bytes().into())
    }
}

impl fmt::Debug for Seed {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str("Seed(hidden)")
    }
}

/// Writes bytes as lower-case hexadecimal digits.
pub(crate) fn to_hex(bytes: impl IntoIterator<Item = u8>) -> String {
    bytes
        .into_iter()
        .flat_map(|byte| [byte >> 4, byte & 0xf])
        .map(|digit| char::from(b"0123456789abcdef"[usize::from(digit)]))
        .collect()
}

fn hex_value(digit: u8) -> Result<u8, SeedError> {
    match digit {
        b'0'..=b'9' => Ok(digit - b'0'),
        b'a'..=b'f' => Ok(digit - b'a' + 10),
        _ => Err(SeedError::NotHex),
    }
}

/// The game seed, which only the game receives.
pub fn game_seed(master: &Seed) -> Seed {
    master.derive("ergodiac/1/game")
}

/// The bot seed for a seat, counted from 0. Only that bot receives it.
pub fn bot_seed(master: &Seed, seat: u32) -> Seed {
    master.derive(&format!("ergodiac/1/bot/{seat}"))
}

/// The key of one named stream of a game.
///
/// # Errors
///
/// [`SeedError::StreamName`] if the name does not match `[a-z0-9_.]{1,64}`.
pub fn stream_key(game_seed: &Seed, name: &str) -> Result<Seed, SeedError> {
    let allowed = |byte: u8| matches!(byte, b'a'..=b'z' | b'0'..=b'9' | b'_' | b'.');
    if name.is_empty() || name.len() > MAX_NAME_LENGTH || !name.bytes().all(allowed) {
        return Err(SeedError::StreamName);
    }
    Ok(game_seed.derive(&format!("ergodiac/1/stream/{name}")))
}
