//! Cut a bot's output into lines and count what it writes.

/// The most bytes in a line, including its newline.
pub const MAX_LINE: usize = 65_536;
/// How many more lines the bot may write than it was asked for.
pub const EXTRA_LINES: usize = 101;
/// The most bytes that may be thrown away from overlong lines.
pub const MAX_THROWN: usize = 1 << 20;

/// A line found in the bot's output.
#[derive(Debug, Eq, PartialEq)]
pub enum Line {
    /// A whole line without its newline.
    Reply(Vec<u8>),
    /// The first byte too many in a line.
    TooLong,
}

/// A bot's unfinished line and its remaining output allowance.
#[derive(Debug)]
pub struct Lines {
    start: Vec<u8>,
    left: usize,
    thrown: usize,
    skipping: bool,
    exceeded: bool,
}

impl Default for Lines {
    fn default() -> Self {
        Self {
            start: Vec::new(),
            left: EXTRA_LINES,
            thrown: 0,
            skipping: false,
            exceeded: false,
        }
    }
}

impl Lines {
    /// Allow one more line for a request sent to the bot.
    pub fn asked(&mut self) {
        self.left = self.left.saturating_add(1);
    }

    /// Report each line in order. Return whether the bot has written too much.
    pub fn feed(&mut self, mut chunk: &[u8], mut found: impl FnMut(Line)) -> bool {
        while !chunk.is_empty() && !self.exceeded {
            let room = if self.skipping {
                MAX_THROWN + 1 - self.thrown
            } else {
                MAX_LINE - self.start.len()
            };
            let part = &chunk[..chunk.len().min(room)];
            let newline = part.iter().position(|&byte| byte == b'\n');
            let len = newline.unwrap_or(part.len());
            chunk = &chunk[len + usize::from(newline.is_some())..];

            if self.skipping {
                self.thrown += len;
                self.skipping = newline.is_none();
            } else if newline.is_some() || len == room {
                if self.left == 0 {
                    self.exceeded = true;
                    break;
                }
                self.left -= 1;
                if let Some(end) = newline {
                    self.extend(&part[..end]);
                    found(Line::Reply(std::mem::take(&mut self.start)));
                } else {
                    self.start.clear();
                    self.skipping = true;
                    self.thrown += MAX_LINE;
                    found(Line::TooLong);
                }
            } else {
                self.extend(part);
            }
            self.exceeded = self.thrown > MAX_THROWN;
        }
        self.exceeded
    }

    fn extend(&mut self, bytes: &[u8]) {
        let needed = self.start.len() + bytes.len();
        let capacity = self.start.capacity();
        if needed > capacity {
            let next = needed.max((capacity * 2).min(MAX_LINE));
            self.start.reserve_exact(next - self.start.len());
        }
        self.start.extend_from_slice(bytes);
    }

    /// Throw away any unfinished line when the output closes.
    pub fn discard_partial(&mut self) {
        self.start.clear();
    }
}
