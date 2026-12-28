//! The facts, limits and log of one bot.

use std::collections::VecDeque;

use crate::facts::{Fact, Kind};
use crate::lines::{Line, Lines};

/// The most bytes that may wait for the bot when its time ends.
pub const MAX_UNREAD: usize = 1 << 23;
/// The most bytes kept from the bot's standard error.
pub const MAX_LOG: usize = 1 << 20;

/// The state of one bot as seen by the match loop.
#[derive(Debug, Default)]
pub struct Record {
    lines: Lines,
    facts: VecDeque<Fact>,
    final_fact: Option<Fact>,
    ending: Option<i64>,
    unread: usize,
    log: Vec<u8>,
}

fn line_fact(line: Line, at: i64) -> Fact {
    match line {
        Line::Reply(line) => Fact {
            line,
            ..Fact::new(Kind::Reply, at)
        },
        Line::TooLong => Fact::new(Kind::TooLong, at),
    }
}

impl Record {
    #[cfg(target_os = "linux")]
    pub(crate) fn fact_count(&self) -> usize {
        self.facts.len() + usize::from(self.final_fact.is_some())
    }

    /// Queue a line found at the given time.
    pub fn add(&mut self, line: Line, at: i64) {
        self.facts.push_back(line_fact(line, at));
    }

    /// Queue facts from a read at the given time. Return whether output broke a limit.
    pub fn feed(&mut self, chunk: &[u8], at: i64) -> bool {
        let exceeded = self
            .lines
            .feed(chunk, |line| self.facts.push_back(line_fact(line, at)));
        if exceeded {
            self.finish(Kind::LimitExceeded, at, "it wrote too much", true);
        }
        exceeded
    }

    /// Throw away any unfinished line at the end of output.
    pub fn end_output(&mut self) {
        self.lines.discard_partial();
    }

    /// Set the final fact for a final kind, if it has yet to be set.
    pub fn finish(&mut self, kind: Kind, at: i64, detail: impl Into<String>, by_bot: bool) {
        self.final_fact.get_or_insert_with(|| Fact {
            detail: detail.into(),
            by_bot,
            ..Fact::new(kind, at)
        });
    }

    /// Keep the first time at which the bot was known to be ending.
    pub fn mark_ending(&mut self, at: i64) {
        self.ending.get_or_insert(at);
    }

    /// The time at which the bot was first known to be ending.
    pub fn ending(&self) -> Option<i64> {
        self.ending
    }

    /// Allow one more line for a request sent to the bot.
    pub fn asked(&mut self) {
        self.lines.asked();
    }

    /// Count bytes that have been sent and wait to be written.
    pub fn sent(&mut self, bytes: usize) {
        self.unread = self.unread.saturating_add(bytes);
    }

    /// Remove bytes that have been written to the bot.
    pub fn written(&mut self, bytes: usize) {
        self.unread = self.unread.saturating_sub(bytes);
    }

    /// Set a final fact if too many bytes still wait for the bot.
    pub fn judge_unread(&mut self, at: i64) -> Option<&Fact> {
        if self.unread <= MAX_UNREAD {
            return None;
        }
        let detail = "it did not read what it was sent";
        self.finish(Kind::LimitExceeded, at, detail, true);
        self.final_fact.as_ref()
    }

    /// Take the next fact by the deadline, if it is known now.
    pub fn poll(&mut self, deadline: i64, now: i64) -> Option<Fact> {
        match (self.facts.front(), &self.final_fact) {
            (Some(front), _) if front.at <= deadline => return self.facts.pop_front(),
            (None, Some(fact)) if fact.at <= deadline => return Some(fact.clone()),
            (None, None) if self.ending.is_some_and(|at| at <= deadline) => return None,
            _ if now < deadline => return None,
            _ => {}
        }
        self.judge_unread(deadline)
            .cloned()
            .or(Some(Fact::new(Kind::Timeout, deadline)))
    }

    /// Keep as much of standard error as fits in the log.
    pub fn keep_log(&mut self, chunk: &[u8]) {
        self.log
            .extend_from_slice(&chunk[..chunk.len().min(MAX_LOG - self.log.len())]);
    }

    /// The part of standard error kept for the author.
    pub fn log(&self) -> &[u8] {
        &self.log
    }
}
