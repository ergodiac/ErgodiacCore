use std::ffi::OsStr;
use std::io::{self, Read};
use std::os::fd::OwnedFd;
use std::path::Path;
use std::sync::mpsc::{self, Receiver, Sender, TryRecvError};
use std::sync::{Arc, Mutex, PoisonError};
use std::thread::{self, JoinHandle};
use std::time::Duration;

use rustix::event::{PollFd, PollFlags, Timespec, poll};
use rustix::io::{Errno, read};
use rustix::process::{Signal, pidfd_send_signal};

use super::{after, now, remaining, wake};
use crate::facts::Kind;
use crate::program::{Plan, Program};
use crate::record::Record;

#[cfg(test)]
mod tests;

const DEADLINE: Duration = Duration::from_secs(3);
const RESET_DEADLINE: Duration = Duration::from_secs(10);
const EXIT_DEADLINE: Duration = Duration::from_millis(500);
const SCOPE_APPEARANCE: Duration = Duration::from_millis(150);
// Allow for the launcher to exit, show, stop, reset and a little scheduling time.
pub(super) const FINISH_DEADLINE: Duration = Duration::from_secs(17);
const RETRY: Duration = Duration::from_millis(10);

#[derive(Debug)]
pub(super) struct Fenced {
    // The watcher never locks this. Controlling a group can touch the filesystem.
    pub(super) program: Arc<Mutex<Option<Program>>>,
    pub(super) helper: Option<JoinHandle<()>>,
    pub(super) finished: bool,
    query: Option<(Plan, std::ffi::OsString)>,
    answer: Receiver<Report>,
    report: Option<Sender<Report>>,
}

#[derive(Debug)]
struct Report {
    limit: Result<bool, String>,
    forced: bool,
    ran: bool,
    code: Option<i32>,
}

impl Fenced {
    pub(super) fn new(program: Program, plan: &Plan, unit: &OsStr) -> Self {
        let (report, answer) = mpsc::channel();
        Self {
            program: Arc::new(Mutex::new(Some(program))),
            helper: None,
            finished: false,
            query: Some((
                Plan {
                    folder: plan.folder.clone(),
                    environment: plan.environment.clone(),
                    ..Plan::default()
                },
                unit.to_owned(),
            )),
            answer,
            report: Some(report),
        }
    }

    pub(super) fn end(&mut self, wake_fd: &Arc<OwnedFd>, exit: Option<&OwnedFd>) {
        let Some((mut plan, unit)) = self.query.take() else {
            return;
        };
        let program = Arc::clone(&self.program);
        let wake_fd = Arc::clone(wake_fd);
        let Some(report) = self.report.take() else {
            return;
        };
        self.helper = thread::Builder::new()
            .spawn(move || {
                let Some(mut program) = program
                    .lock()
                    .unwrap_or_else(PoisonError::into_inner)
                    .take()
                else {
                    drop(report);
                    wake(&wake_fd);
                    return;
                };
                let answer = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                    let missing_scope = program.scope_is_missing();
                    program.end();
                    let _ = await_exit(&program, after(EXIT_DEADLINE));
                    let forced = program.forced();
                    let limit = if forced {
                        query_limit(&mut plan, &unit, true, missing_scope)
                    } else {
                        broken_limit(&mut plan, &unit)
                    };
                    let ran = forced || program.bot_ran();
                    let code = program.collect();
                    Report {
                        limit,
                        forced,
                        ran,
                        code,
                    }
                }));
                // A failed query still leaves a scope to clear. Publish its error before
                // trying systemd again so the second command cannot delay that fact.
                let clear_after_error = answer.ok().and_then(|answer| {
                    let clear = answer.limit.is_err().then_some(answer.forced);
                    let _ = report.send(answer);
                    clear
                });
                drop(report);
                wake(&wake_fd);
                if let Some(stop) = clear_after_error {
                    clear_scope(&mut plan, &unit, stop);
                }
            })
            .ok();
        if self.helper.is_none()
            && let Some(exit) = exit
        {
            let _ = pidfd_send_signal(exit, Signal::KILL);
        }
    }

    pub(super) fn finish(&mut self, record: &mut Record, at: i64) {
        let answer = match self.answer.try_recv() {
            Ok(answer) => answer.reason(record.log()),
            Err(TryRecvError::Empty) => return,
            Err(TryRecvError::Disconnected) => failure("the fence helper failed"),
        };
        record.finish(answer.0, at, answer.1, answer.2);
        self.finished = true;
    }
}

impl Report {
    fn reason(self, log: &[u8]) -> (Kind, String, bool) {
        match self.limit {
            Err(error) => (Kind::NotStarted, error, false),
            Ok(true) => (Kind::LimitExceeded, "it used too much memory".into(), true),
            Ok(false) if !self.forced && !self.ran => {
                let text = String::from_utf8_lossy(&log[..log.len().min(300)]);
                let trimmed = text.trim();
                let detail = if trimmed.is_empty() {
                    "the fence ended"
                } else {
                    trimmed
                };
                (
                    Kind::NotStarted,
                    detail.into(),
                    log.starts_with(b"bwrap: execvp "),
                )
            }
            Ok(false) => exit_reason(self.code),
        }
    }
}

pub(super) fn cpu_ns(group: &Path) -> Option<u64> {
    // The group can outlive its launcher and the final fact.
    let mut text = String::new();
    std::fs::File::open(group.join("cpu.stat"))
        .ok()?
        .take(4096)
        .read_to_string(&mut text)
        .ok()?;
    text.lines()
        .find_map(|line| line.strip_prefix("usage_usec "))?
        .parse::<u64>()
        .ok()?
        .checked_mul(1000)
}

pub(super) fn exit_reason(code: Option<i32>) -> (Kind, String, bool) {
    code.map_or_else(
        || failure("the bot's exit code is unavailable"),
        |code| (Kind::Exited, format!("it ended with code {code}"), true),
    )
}

fn failure(detail: &str) -> (Kind, String, bool) {
    (Kind::SupervisorFailed, detail.into(), false)
}

#[derive(Debug, PartialEq, Eq)]
struct Answer {
    final_state: bool,
    failed: bool,
    oom: bool,
}

fn interpret(text: &str) -> Answer {
    let mut active = "";
    let mut result = "";
    for line in text.lines() {
        if let Some(("ActiveState", value)) = line.split_once('=') {
            active = value;
        } else if let Some(("Result", value)) = line.split_once('=') {
            result = value;
        }
    }
    Answer {
        final_state: matches!(active, "failed" | "inactive"),
        failed: active == "failed",
        oom: result == "oom-kill",
    }
}

fn broken_limit(plan: &mut Plan, unit: &OsStr) -> Result<bool, String> {
    query_limit(plan, unit, false, false)
}

fn query_limit(
    plan: &mut Plan,
    unit: &OsStr,
    forced: bool,
    wait_for_scope: bool,
) -> Result<bool, String> {
    let until = after(DEADLINE);
    let mut oom = false;
    let mut retry = false;
    let mut seen = false;
    let mut appearance = None;
    while !retry || now() < until {
        let args = [
            OsStr::new("show"),
            unit,
            "-p".as_ref(),
            "ActiveState".as_ref(),
            "-p".as_ref(),
            "Result".as_ref(),
            "-p".as_ref(),
            "LoadState".as_ref(),
        ];
        let text = match systemctl(plan, &args, appearance.unwrap_or(until)) {
            Ok(text) => text,
            Err(_) if appearance.is_some() => break,
            // The first question has the full deadline. Later ones can be cut short.
            Err(error) if retry && error.kind() == io::ErrorKind::TimedOut => break,
            Err(error) => return Err(format!("the user's systemd does not answer: {error}")),
        };
        let answer = interpret(&text);
        // The reason can come before the end, and systemd can only be made to forget the end.
        oom |= answer.oom;
        let pending = wait_for_scope && text.lines().any(|line| line == "LoadState=not-found");
        if pending {
            // systemd can still create a failed scope from the killed launcher's request.
            appearance.get_or_insert_with(|| after(SCOPE_APPEARANCE).min(until));
        } else if answer.final_state || (forced && seen) {
            if answer.failed || forced {
                clear_scope(plan, unit, !answer.failed);
            }
            return Ok(oom);
        } else {
            appearance = None;
            seen = true;
        }
        retry = true;
        thread::sleep(remaining(appearance.unwrap_or(until)).min(RETRY));
    }
    // The scope can become failed after the last answer. Try to clear it even though
    // we have already stopped asking about its state.
    clear_scope(plan, unit, forced);
    Ok(oom)
}

fn clear_scope(plan: &mut Plan, unit: &OsStr, stop: bool) {
    if stop {
        let _ = systemctl(plan, &["stop".as_ref(), unit], after(DEADLINE));
    }
    // An inactive or already removed scope needs no further cleanup.
    let _ = systemctl(
        plan,
        &["reset-failed".as_ref(), unit],
        after(RESET_DEADLINE),
    );
}

fn systemctl(plan: &mut Plan, args: &[&OsStr], until: i64) -> io::Result<String> {
    plan.command = ["systemctl".into(), "--user".into()]
        .into_iter()
        .chain(args.iter().map(|word| (*word).to_owned()))
        .collect();
    let timeout = || {
        let message = if args.first() == Some(&OsStr::new("reset-failed")) {
            "systemctl reset-failed took more than 10 seconds"
        } else {
            "systemctl took more than 3 seconds"
        };
        io::Error::new(io::ErrorKind::TimedOut, message)
    };
    if remaining(until).is_zero() {
        return Err(timeout());
    }
    let (mut program, pipes) = Program::start_systemctl(plan)?;
    drop(pipes.input);
    let mut logs = [
        (Some(pipes.output), Vec::new()),
        (Some(pipes.error), Vec::new()),
    ];
    let mut bytes = [0; 4096];
    loop {
        let left = remaining(until);
        if left.is_zero() {
            return Err(timeout());
        }
        let ended = program.has_ended();
        let mut progress = false;
        for (fd, log) in &mut logs {
            let Some(pipe) = fd else { continue };
            match read(pipe, &mut bytes) {
                Ok(0) => *fd = None,
                Ok(size) => {
                    progress = true;
                    log.extend_from_slice(&bytes[..size.min(65_536 - log.len())]);
                }
                Err(Errno::AGAIN | Errno::INTR) => {}
                Err(error) => return Err(error.into()),
            }
        }
        if ended && !progress {
            return match program.collect() {
                Some(0) => Ok(String::from_utf8_lossy(&logs[0].1).into_owned()),
                code => {
                    let stderr = String::from_utf8_lossy(&logs[1].1);
                    Err(io::Error::other(format!(
                        "systemctl ended with code {}: {}",
                        code.unwrap_or(0),
                        stderr.trim()
                    )))
                }
            };
        }
        let mut fds: Vec<_> = program
            .pidfd()
            .into_iter()
            .map(|fd| PollFd::from_borrowed_fd(fd, PollFlags::IN))
            .collect();
        fds.extend(
            logs.iter()
                .filter_map(|(fd, _)| fd.as_ref())
                .map(|fd| PollFd::new(fd, PollFlags::IN)),
        );
        poll_until(&mut fds, left)?;
    }
}

fn await_exit(program: &Program, until: i64) -> io::Result<()> {
    if let Some(fd) = program.pidfd() {
        let mut fds = [PollFd::from_borrowed_fd(fd, PollFlags::IN)];
        while !program.has_ended() && !remaining(until).is_zero() {
            poll_until(&mut fds, remaining(until))?;
        }
    }
    Ok(())
}

fn poll_until(fds: &mut [PollFd<'_>], left: Duration) -> io::Result<()> {
    let timeout = Timespec::try_from(left).map_err(io::Error::other)?;
    match poll(fds, Some(&timeout)) {
        Ok(_) | Err(Errno::INTR) => Ok(()),
        Err(error) => Err(error.into()),
    }
}
