use std::collections::BTreeMap;
use std::ffi::OsString;
use std::fs::File;
use std::io::{self, Write};
use std::path::Path;
use std::sync::Arc;
use std::sync::mpsc::{self, Receiver, Sender};
use std::thread::{self, JoinHandle};

use super::{Shared, Watched, now, os_message};
use crate::facts::Kind;

#[cfg(test)]
mod tests;

pub(super) const STALLED: &str = "the copy writer did not finish";
const PATIENCE: i64 = 5_000_000_000;

#[derive(Debug)]
pub(super) struct Copy {
    pub(super) name: OsString,
    pub(super) pending: usize,
    until: Option<i64>,
    #[cfg(test)]
    patience: i64,
}

impl Copy {
    pub(super) fn new(name: OsString) -> Self {
        Self {
            name,
            pending: 0,
            until: None,
            #[cfg(test)]
            patience: PATIENCE,
        }
    }

    pub(super) fn mark_exit(&mut self, at: i64) {
        #[cfg(not(test))]
        let patience = PATIENCE;
        #[cfg(test)]
        let patience = self.patience;
        self.until = Some(at + patience);
    }

    pub(super) fn deadline(&self) -> Option<i64> {
        self.until.filter(|_| self.pending > 0)
    }
}

pub(super) enum Job {
    Open(usize, File),
    Write(usize, Arc<Vec<u8>>),
    #[cfg(test)]
    Hold(Receiver<()>),
}

pub(super) fn open(path: &Path) -> io::Result<File> {
    File::options().write(true).create_new(true).open(path)
}

pub(super) fn start(shared: &Arc<Shared>) -> io::Result<(Sender<Job>, JoinHandle<()>)> {
    let (send, jobs) = mpsc::channel();
    let shared = Arc::clone(shared);
    let thread = thread::Builder::new().spawn(move || run(&shared, &jobs))?;
    Ok((send, thread))
}

fn run(shared: &Shared, jobs: &Receiver<Job>) {
    let mut files = BTreeMap::new();
    for job in jobs {
        match job {
            #[cfg(test)]
            Job::Hold(release) => {
                let _ = release.recv();
            }
            Job::Open(seat, file) => {
                files.insert(seat, file);
            }
            Job::Write(seat, bytes) => {
                let Some(file) = files.get_mut(&seat) else {
                    continue;
                };
                let result = file.write_all(&bytes);
                if result.is_err() {
                    files.remove(&seat);
                }
                let mut state = shared.lock();
                let bot = &mut state.bots[seat];
                if let Err(error) = result {
                    let changed = failed(bot, shared, &os_message(&error));
                    shared.notify(&mut state, changed);
                } else if let Some(copy) = &mut bot.copy {
                    copy.pending -= 1;
                }
                shared.wake();
            }
        }
    }
}

pub(super) fn failed(bot: &mut Watched, shared: &Shared, detail: &str) -> usize {
    let Some(copy) = bot.copy.take() else {
        return 0;
    };
    let before = bot.record.fact_count();
    bot.record.finish(
        Kind::SupervisorFailed,
        bot.record.ending().unwrap_or_else(now),
        message(&copy.name, detail),
        false,
    );
    bot.close_input();
    bot.output = None;
    bot.end(&shared.wake);
    bot.record.fact_count() - before
}

pub(super) fn message(name: &std::ffi::OsStr, detail: &str) -> String {
    format!(
        "what a bot was sent cannot be kept in {}: {detail}",
        name.to_string_lossy()
    )
}
