//! Facts that the supervisor reports to the match loop.

/// What happened to a bot.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Kind {
    /// A whole line arrived.
    Reply,
    /// A line was too long.
    TooLong,
    /// Nothing arrived by the deadline.
    Timeout,
    /// The program ended or closed its output.
    Exited,
    /// The bot broke a limit.
    LimitExceeded,
    /// The program could not be started.
    NotStarted,
    /// The supervisor or the machine failed.
    SupervisorFailed,
}

impl Kind {
    /// The name used in the specification and the replay.
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Reply => "reply",
            Self::TooLong => "too_long",
            Self::Timeout => "timeout",
            Self::Exited => "exited",
            Self::LimitExceeded => "limit_exceeded",
            Self::NotStarted => "not_started",
            Self::SupervisorFailed => "supervisor_failed",
        }
    }
}

/// Something that happened to one bot.
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Fact {
    /// What happened.
    pub kind: Kind,
    /// When it happened, in nanoseconds of the supervisor's clock.
    pub at: i64,
    /// For a reply, the line without its newline.
    pub line: Vec<u8>,
    /// An explanation for the organiser, with none of the bot's output.
    pub detail: String,
    /// For a failed start, whether the bot's command or files caused it.
    pub by_bot: bool,
}

impl Fact {
    /// A fact with an empty line and detail, attributed to the bot.
    pub const fn new(kind: Kind, at: i64) -> Self {
        Self {
            kind,
            at,
            line: Vec::new(),
            detail: String::new(),
            by_bot: true,
        }
    }
}
