//! Watch the programs of a match on Linux.

use std::collections::VecDeque;
use std::io;
use std::os::fd::OwnedFd;
use std::path::Path;
use std::sync::{Arc, Condvar, Mutex, MutexGuard, OnceLock, PoisonError, Weak};
use std::thread::{self, JoinHandle};
use std::time::Duration;

use rustix::event::{EventfdFlags, eventfd};
use rustix::io::{Errno, retry_on_intr};
use rustix::time::{ClockId, clock_gettime};

use crate::facts::{Fact, Kind};
use crate::program::{Pipes, Plan, Program};
use crate::record::Record;

mod copies;
mod poll;
mod systemd;
use systemd::Fenced;
#[cfg(test)]
mod tests;

// Signals sent 20 ms apart should reach Python in order. CPython runs simultaneous pending
// handlers in order of signal number.
const SIGNAL_CHECK_INTERVAL: Duration = Duration::from_millis(10);

/// The programs of one match. Start them from a thread that lives as long as the match.
/// The fence ends the bot when that thread exits.
#[derive(Debug)]
pub struct Match {
    shared: Arc<Shared>,
    watcher: Option<JoinHandle<()>>,
    writer: Option<JoinHandle<()>>,
    forced: Arc<OnceLock<Vec<bool>>>,
}

/// Read the clock and wait for changes independently of the match's starter.
#[derive(Clone, Debug)]
pub struct Monitor(Arc<Shared>);

/// The threads and state needed to finish stopping a match.
#[derive(Debug)]
pub struct Stopping {
    shared: Arc<Shared>,
    watcher: JoinHandle<()>,
    writer: Option<JoinHandle<()>>,
    forced: Arc<OnceLock<Vec<bool>>>,
}

/// The match loop's handle to one bot.
#[derive(Debug)]
pub struct Bot {
    shared: Arc<Shared>,
    seat: usize,
    group: Option<std::path::PathBuf>,
    /// The time just before the program was started.
    pub started: i64,
    /// Whether the program started.
    pub launched: bool,
}

#[derive(Debug)]
struct Shared {
    wake: Weak<OwnedFd>,
    changed: Condvar,
    state: Mutex<State>,
    #[cfg(test)]
    cpu: std::sync::atomic::AtomicI64,
    #[cfg(test)]
    panic_watcher: std::sync::atomic::AtomicBool,
}

#[derive(Debug, Default)]
struct State {
    changes: u64,
    closing: bool,
    bots: Vec<Watched>,
    copies: Option<std::sync::mpsc::Sender<copies::Job>>,
}

#[derive(Debug, Default)]
struct Watched {
    record: Record,
    program: Option<Program>,
    fenced: Option<Fenced>,
    exit: Option<Arc<OwnedFd>>,
    input: Option<Arc<OwnedFd>>,
    output: Option<Arc<OwnedFd>>,
    error: Option<Arc<OwnedFd>>,
    pending: VecDeque<Arc<Vec<u8>>>,
    copy: Option<copies::Copy>,
    offset: usize,
    patience: Option<i64>,
}

impl Match {
    /// Start the watching thread.
    ///
    /// # Errors
    /// Returns an error if the wake file or thread could not be made.
    pub fn new() -> io::Result<Self> {
        let wake = Arc::new(eventfd(0, EventfdFlags::CLOEXEC | EventfdFlags::NONBLOCK)?);
        let shared = Arc::new(Shared {
            wake: Arc::downgrade(&wake),
            changed: Condvar::new(),
            state: Mutex::default(),
            #[cfg(test)]
            cpu: std::sync::atomic::AtomicI64::new(0),
            #[cfg(test)]
            panic_watcher: std::sync::atomic::AtomicBool::new(false),
        });
        let watching = Arc::clone(&shared);
        let watcher = thread::Builder::new().spawn(move || poll::watch(&watching, &wake))?;
        Ok(Self {
            shared,
            watcher: Some(watcher),
            writer: None,
            forced: Arc::default(),
        })
    }

    /// Start a bot on the calling thread. A failed start is reported as a fact.
    ///
    /// # Errors
    /// Returns an error if the match is stopping or has stopped.
    pub fn start(&mut self, plan: &Plan) -> io::Result<Bot> {
        self.start_bot(plan, None)
    }

    /// Start a bot and keep a copy of the bytes it is sent in a new file.
    ///
    /// # Errors
    /// Returns an error if the match is stopping or has stopped. A failure to open
    /// the copy or to start the program is reported as a fact.
    pub fn start_with_copy(&mut self, plan: &Plan, path: &Path) -> io::Result<Bot> {
        self.start_bot(plan, Some(path))
    }

    fn start_bot(&mut self, plan: &Plan, path: Option<&Path>) -> io::Result<Bot> {
        if self.shared.lock().closing {
            return Err(io::Error::other("the supervisor has stopped"));
        }
        let prepared = path
            .map(|path| {
                let name = path.file_name().unwrap_or_default().to_owned();
                self.open_copy(path)
                    .map(|file| (file, name.clone()))
                    .map_err(|error| copies::message(&name, &os_message(&error)))
            })
            .transpose();
        let started = now();
        let mut bot = Watched::default();
        let mut copy_file = None;
        match prepared {
            Ok(copy) => match launch(plan) {
                Ok((
                    program,
                    Pipes {
                        input,
                        output,
                        error,
                    },
                    exit,
                )) => {
                    if let Some(unit) = plan.group.as_deref().and_then(std::path::Path::file_name) {
                        bot.fenced = Some(Fenced::new(program, plan, unit));
                    } else {
                        bot.program = Some(program);
                    }
                    bot.exit = Some(Arc::new(exit));
                    bot.input = Some(Arc::new(input));
                    bot.output = Some(Arc::new(output));
                    bot.error = Some(Arc::new(error));
                    copy_file = copy;
                }
                Err(error) => {
                    let mut detail = os_message(&error);
                    let mut by_bot = own_fault(&error);
                    if plan.group.is_some() && error.kind() == io::ErrorKind::NotFound {
                        detail =
                            format!("the fence needs a program that is not installed: {detail}");
                        by_bot = false;
                    }
                    bot.record.finish(Kind::NotStarted, now(), detail, by_bot);
                }
            },
            Err(message) => bot
                .record
                .finish(Kind::SupervisorFailed, now(), message, false),
        }
        let (seat, queue) = {
            let state = self.shared.lock();
            (state.bots.len(), state.copies.clone())
        };
        if let Some((file, name)) = copy_file {
            bot.copy = Some(copies::Copy::new(name));
            if queue.is_none_or(|queue| queue.send(copies::Job::Open(seat, file)).is_err()) {
                copies::failed(&mut bot, &self.shared, "the copy writer stopped");
            }
        }
        let mut state = self.shared.lock();
        if state.closing {
            drop(state);
            return Err(io::Error::other("the supervisor has stopped"));
        }
        let group = bot.fenced.as_ref().and_then(|_| plan.group.clone());
        self.shared.notify(&mut state, bot.record.fact_count());
        let launched = bot.exit.is_some();
        state.bots.push(bot);
        self.shared.wake();
        Ok(Bot {
            shared: Arc::clone(&self.shared),
            seat,
            group,
            started,
            launched,
        })
    }

    fn open_copy(&mut self, path: &Path) -> io::Result<std::fs::File> {
        let file = copies::open(path)?;
        if self.writer.is_none() {
            let (queue, writer) = copies::start(&self.shared)?;
            self.shared.lock().copies = Some(queue);
            self.writer = Some(writer);
        }
        Ok(file)
    }

    /// Keep a handle for reading the clock and waiting for changes.
    pub fn monitor(&self) -> Monitor {
        Monitor(Arc::clone(&self.shared))
    }

    /// The time on `CLOCK_MONOTONIC`, in nanoseconds.
    pub fn now(&self) -> i64 {
        self.monitor().now()
    }

    /// A number that changes with every new fact and when a bot starts ending.
    pub fn changes(&self) -> u64 {
        self.monitor().changes()
    }

    /// Wait until the count changes or the deadline comes.
    pub fn wait(&self, seen: u64, until: i64) {
        self.monitor().wait(seen, until);
    }

    /// Close input after the queued bytes, then stop the remaining bots after a shared grace.
    /// Return which bots were still running at the end of the grace.
    pub fn stop(&mut self, grace: Duration) -> &[bool] {
        if let Some(stopping) = self.begin_stop(|_| {}) {
            stopping.finish(grace, || {});
        }
        self.stopped().unwrap_or_default()
    }

    /// Resume the bots and arrange to close their input after the queued bytes.
    /// Report any error while resuming a bot.
    pub fn begin_stop(&mut self, mut resume_failed: impl FnMut(io::Error)) -> Option<Stopping> {
        let watcher = self.watcher.take()?;
        let seats = self.shared.lock().bots.len();
        for seat in 0..seats {
            if let Err(error) = self
                .shared
                .control(seat, |program| program.map_or(Ok(()), Program::resume))
            {
                resume_failed(error);
            }
        }
        {
            let mut state = self.shared.lock();
            state.closing = true;
            state.copies = None;
        }
        self.shared.wake();
        Some(Stopping {
            shared: Arc::clone(&self.shared),
            watcher,
            writer: self.writer.take(),
            forced: Arc::clone(&self.forced),
        })
    }

    /// Which bots were forced to end, once stopping is complete.
    pub fn stopped(&self) -> Option<&[bool]> {
        self.forced.get().map(Vec::as_slice)
    }
}

impl Monitor {
    /// The time on `CLOCK_MONOTONIC`, in nanoseconds.
    pub fn now(&self) -> i64 {
        now()
    }

    /// A number that changes with every new fact and when a bot starts ending.
    pub fn changes(&self) -> u64 {
        self.0.lock().changes
    }

    /// Wait until the count changes or the deadline comes.
    pub fn wait(&self, seen: u64, until: i64) {
        self.0.wait_until(until, |state| state.changes == seen);
    }

    /// Wait through one interval for checking signals. Say whether the wait is over.
    pub fn wait_slice(&self, seen: u64, until: i64) -> bool {
        self.wait(seen, slice(until));
        self.changes() != seen || self.now() >= until
    }
}

impl Stopping {
    /// Finish stopping, calling `check` at least every 10 ms while waiting.
    /// The callback runs without a lock, and may end a bot.
    pub fn finish(self, grace: Duration, mut check: impl FnMut()) {
        let until = after(grace);
        let live = |state: &State| state.bots.iter().any(Watched::live);
        while live(&self.shared.lock()) && now() < until {
            self.shared.wait_until(slice(until), live);
            check();
        }
        let forced = {
            let mut state = self.shared.lock();
            let forced: Vec<_> = state.bots.iter().map(poll::still_running).collect();
            for (bot, forced) in state.bots.iter_mut().zip(&forced) {
                if *forced {
                    bot.end(&self.shared);
                }
            }
            forced
        };
        self.shared.wake();
        // The fence can spend three seconds each on the reason and on forgetting a failed
        // scope, then half a second waiting for the launcher to end.
        let until = after(Duration::from_secs(7));
        if let Some(writer) = self.writer {
            join_until(writer, after(Duration::from_secs(5)), &mut check);
            let mut state = self.shared.lock();
            let changed = state
                .bots
                .iter_mut()
                .filter(|bot| bot.copy_pending())
                .map(|bot| copies::failed(bot, &self.shared, copies::STALLED))
                .sum();
            self.shared.notify(&mut state, changed);
            drop(state);
            self.shared.wake();
        }
        join_until(self.watcher, until, &mut check);
        let helpers: Vec<_> = self
            .shared
            .lock()
            .bots
            .iter_mut()
            .filter_map(|bot| bot.fenced.as_mut()?.helper.take())
            .collect();
        for helper in helpers {
            join_until(helper, until, &mut check);
        }
        let _ = self.forced.set(forced);
    }
}

impl Drop for Match {
    fn drop(&mut self) {
        self.stop(Duration::ZERO);
    }
}

impl Bot {
    /// Queue bytes for the bot. Allow another line if these bytes ask for one.
    pub fn send(&self, bytes: Vec<u8>, asks: bool) {
        let bytes = Arc::new(bytes);
        let mut state = self.shared.lock();
        if state.closing {
            return;
        }
        let State { bots, copies, .. } = &mut *state;
        let bot = &mut bots[self.seat];
        if bot.exit.is_none() {
            return;
        }
        if asks {
            bot.record.asked();
        }
        bot.record.sent(bytes.len());
        if bytes.is_empty() {
            return;
        }
        if let (Some(copy), Some(queue)) = (&mut bot.copy, copies) {
            if queue
                .send(copies::Job::Write(self.seat, Arc::clone(&bytes)))
                .is_err()
            {
                let changed = copies::failed(bot, &self.shared, "the copy writer stopped");
                self.shared.notify(&mut state, changed);
                self.shared.wake();
                return;
            }
            copy.pending += 1;
        }
        if bot.input.is_some() {
            bot.pending.push_back(bytes);
            self.shared.wake();
        }
    }

    /// Take a fact by the deadline if one is known, or judge unread input at the deadline.
    pub fn poll(&self, deadline: i64) -> Option<Fact> {
        self.judge(|record| record.poll(deadline, now()))
    }

    /// End the bot if too much of its input still waits to be written.
    pub fn judge_unread(&self, at: i64) -> Option<Fact> {
        self.judge(|record| record.judge_unread(at).cloned())
    }

    fn judge(&self, check: impl FnOnce(&mut Record) -> Option<Fact>) -> Option<Fact> {
        let mut state = self.shared.lock();
        let bot = &mut state.bots[self.seat];
        let before = bot.record.fact_count();
        let fact = check(&mut bot.record);
        if bot.record.fact_count() > before {
            bot.end(&self.shared);
            self.shared.notify(&mut state, 1);
        }
        fact
    }

    /// Pause the bot and its children.
    ///
    /// # Errors
    /// Returns an error if they could not be paused.
    pub fn pause(&self) -> io::Result<()> {
        self.control(Program::pause)
    }

    /// Resume the bot and its children.
    ///
    /// # Errors
    /// Returns an error if they could not be resumed.
    pub fn resume(&self) -> io::Result<()> {
        self.control(Program::resume)
    }

    fn control(&self, operation: impl FnOnce(&mut Program) -> io::Result<()>) -> io::Result<()> {
        self.shared
            .control(self.seat, |program| program.map_or(Ok(()), operation))
    }

    /// End the bot and its children.
    pub fn end(&self) {
        self.shared.lock().bots[self.seat].end(&self.shared);
    }

    /// Processor time in nanoseconds, if the system reports it.
    pub fn cpu_ns(&self) -> Option<u64> {
        self.group.as_deref().and_then(systemd::cpu_ns)
    }

    /// The standard error kept for the author.
    pub fn take_log(&self) -> Vec<u8> {
        self.shared.lock().bots[self.seat].record.log().to_vec()
    }
}

impl Shared {
    fn lock(&self) -> MutexGuard<'_, State> {
        self.state.lock().unwrap_or_else(PoisonError::into_inner)
    }

    fn notify(&self, state: &mut State, count: usize) {
        if count != 0 {
            state.changes = state.changes.wrapping_add(count as u64);
            self.changed.notify_all();
        }
    }

    fn wake(&self) {
        if let Some(fd) = self.wake.upgrade() {
            wake(&fd);
        }
    }

    fn control<T>(&self, seat: usize, operation: impl FnOnce(Option<&mut Program>) -> T) -> T {
        let mut state = self.lock();
        let bot = &mut state.bots[seat];
        if let Some(fenced) = &bot.fenced {
            let program = Arc::clone(&fenced.program);
            drop(state);
            operation(
                program
                    .lock()
                    .unwrap_or_else(PoisonError::into_inner)
                    .as_mut(),
            )
        } else {
            operation(bot.program.as_mut())
        }
    }

    fn wait_until(&self, until: i64, mut pending: impl FnMut(&State) -> bool) {
        let mut state = self.lock();
        while pending(&state) {
            let left = remaining(until);
            if left.is_zero() {
                break;
            }
            (state, _) = self
                .changed
                .wait_timeout(state, left)
                .unwrap_or_else(PoisonError::into_inner);
        }
    }
}

impl Watched {
    fn live(&self) -> bool {
        self.program.is_some() || self.fenced.as_ref().is_some_and(|fenced| !fenced.finished)
    }

    fn end(&mut self, shared: &Shared) {
        if let Some(program) = &mut self.program {
            program.end();
        }
        if let Some(fenced) = &mut self.fenced
            && let Some(wake) = shared.wake.upgrade()
        {
            fenced.end(&wake, self.exit.as_deref());
        }
    }

    fn copy_pending(&self) -> bool {
        self.copy.as_ref().is_some_and(|copy| copy.pending != 0)
    }

    fn close_input(&mut self) {
        self.input = None;
        self.pending.clear();
        self.offset = 0;
    }
}

fn launch(plan: &Plan) -> io::Result<(Program, Pipes, OwnedFd)> {
    let (program, pipes) = Program::start(plan)?;
    let exit = program
        .pidfd()
        .ok_or_else(|| io::Error::other("the bot has no process handle"))?
        .try_clone_to_owned()?;
    Ok((program, pipes, exit))
}

fn wake(fd: &OwnedFd) {
    let _ = retry_on_intr(|| rustix::io::write(fd, &1_u64.to_ne_bytes()));
}

fn os_message(error: &io::Error) -> String {
    let text = error.to_string();
    if let Some(code) = error.raw_os_error()
        && let Some(message) = text.strip_suffix(&format!(" (os error {code})"))
    {
        return message.to_owned();
    }
    text
}

fn own_fault(error: &io::Error) -> bool {
    error.raw_os_error().is_some_and(|code| {
        matches!(
            Errno::from_raw_os_error(code),
            Errno::NOENT
                | Errno::ACCESS
                | Errno::PERM
                | Errno::NOEXEC
                | Errno::NOTDIR
                | Errno::ISDIR
                | Errno::LOOP
                | Errno::NAMETOOLONG
                | Errno::TOOBIG
        )
    })
}

fn now() -> i64 {
    let time = clock_gettime(ClockId::Monotonic);
    time.tv_sec * 1_000_000_000 + time.tv_nsec
}

fn after(duration: Duration) -> i64 {
    now().saturating_add(i64::try_from(duration.as_nanos()).unwrap_or(i64::MAX))
}

fn remaining(until: i64) -> Duration {
    Duration::from_nanos(until.saturating_sub(now()).try_into().unwrap_or(0))
}

fn slice(until: i64) -> i64 {
    until.min(after(SIGNAL_CHECK_INTERVAL))
}

fn join_until(thread: JoinHandle<()>, until: i64, check: &mut impl FnMut()) {
    while !thread.is_finished() {
        let next = slice(until);
        loop {
            let left = remaining(next);
            if left.is_zero() || thread.is_finished() {
                break;
            }
            thread::sleep(left.min(Duration::from_millis(1)));
        }
        check();
        if now() >= until && !thread.is_finished() {
            return;
        }
    }
    let _ = thread.join();
}
