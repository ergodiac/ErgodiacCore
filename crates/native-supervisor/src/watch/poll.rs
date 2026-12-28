use std::os::fd::OwnedFd;
use std::panic::{AssertUnwindSafe, catch_unwind};

use rustix::event::{PollFd, PollFlags, Timespec};
use rustix::io::{Errno, read, write};

use super::{Shared, Watched, copies, now, remaining, systemd::exit_reason};
use crate::facts::Kind;

pub(super) const PATIENCE: i64 = 500_000_000;

#[derive(Clone, Copy)]
enum Pipe {
    Exit,
    Output,
    Error,
    Input,
}

pub(super) fn watch(shared: &Shared, wake: &OwnedFd) {
    if matches!(
        catch_unwind(AssertUnwindSafe(|| run(shared, wake))),
        Ok(Ok(()))
    ) {
        return;
    }
    let mut state = shared.lock();
    state.closing = true;
    let mut count = 0;
    for bot in state.bots.iter_mut().filter(|bot| bot.live()) {
        let before = bot.record.fact_count();
        bot.record.finish(
            Kind::SupervisorFailed,
            now(),
            "the watching thread failed",
            false,
        );
        count += bot.record.fact_count() - before;
        bot.close_input();
        bot.output = None;
        bot.error = None;
        bot.end(shared);
    }
    shared.notify(&mut state, count);
    drop(state);
    let _ = run(shared, wake);
}

fn run(shared: &Shared, wake: &OwnedFd) -> rustix::io::Result<()> {
    let mut chunk = vec![0; 65_536];
    loop {
        let mut state = shared.lock();
        #[cfg(test)]
        assert!(
            !shared
                .panic_watcher
                .swap(false, std::sync::atomic::Ordering::Relaxed),
            "test watcher panic"
        );
        let closing = state.closing;
        let mut count = 0;
        let mut files = Vec::new();
        let mut until = None;
        for (seat, bot) in state
            .bots
            .iter_mut()
            .enumerate()
            .filter(|(_, bot)| bot.live())
        {
            if closing && bot.pending.is_empty() {
                bot.close_input();
            }
            let before = bot.record.fact_count();
            advance(shared, bot);
            count += bot.record.fact_count() - before;
            if !bot.live() {
                shared.changed.notify_all();
            }
            for (pipe, fd) in [
                (Pipe::Exit, &bot.exit),
                (Pipe::Output, &bot.output),
                (Pipe::Error, &bot.error),
                (Pipe::Input, &bot.input),
            ] {
                if let Some(fd) = fd
                    && (!matches!(pipe, Pipe::Input) || !bot.pending.is_empty())
                {
                    files.push((seat, pipe, fd.clone()));
                }
            }
            until = until
                .into_iter()
                .chain(bot.patience)
                .chain(copy_deadline(bot))
                .min();
        }
        shared.notify(&mut state, count);
        if closing && !state.bots.iter().any(Watched::live) {
            return Ok(());
        }
        drop(state);
        let mut fds = vec![PollFd::new(wake, PollFlags::IN)];
        fds.extend(files.iter().map(|(_, pipe, fd)| {
            PollFd::new(
                fd,
                if matches!(pipe, Pipe::Input) {
                    PollFlags::OUT
                } else {
                    PollFlags::IN
                },
            )
        }));
        let timeout = until
            .map(|at| Timespec::try_from(remaining(at)))
            .transpose()
            .ok()
            .flatten();
        #[cfg(test)]
        sample_cpu(shared);
        match rustix::event::poll(&mut fds, timeout.as_ref()) {
            Ok(_) => {}
            Err(Errno::INTR) => continue,
            Err(error) => return Err(error),
        }
        if !fds[0].revents().is_empty() {
            let _ = read(wake, &mut [0; 8]);
        }
        for ((seat, pipe, fd), event) in files.iter().zip(&fds[1..]) {
            if event.revents().is_empty() {
                continue;
            }
            let mut state = shared.lock();
            let bot = &mut state.bots[*seat];
            let before = bot.record.fact_count();
            let ending = bot.record.ending();
            match pipe {
                Pipe::Exit => observe_exit(shared, bot),
                Pipe::Input => write_input(bot),
                Pipe::Output | Pipe::Error => read_output(shared, bot, *pipe, fd, &mut chunk),
            }
            let count =
                bot.record.fact_count() - before + usize::from(ending != bot.record.ending());
            shared.notify(&mut state, count);
        }
    }
}

fn observe_exit(shared: &Shared, bot: &mut Watched) {
    let at = now();
    bot.record.mark_ending(at);
    if let Some(copy) = &mut bot.copy {
        copy.mark_exit(at);
    }
    bot.end(shared);
    bot.exit = None;
    bot.close_input();
    bot.patience = Some(at + PATIENCE);
}

pub(super) fn still_running(bot: &Watched) -> bool {
    bot.exit.as_ref().is_some_and(|fd| {
        let mut fds = [PollFd::new(fd, PollFlags::IN)];
        let ready =
            rustix::io::retry_on_intr(|| rustix::event::poll(&mut fds, Some(&Timespec::default())));
        !matches!(ready, Ok(count) if count > 0)
    })
}

fn copy_deadline(bot: &Watched) -> Option<i64> {
    bot.copy.as_ref().and_then(copies::Copy::deadline)
}

fn advance(shared: &Shared, bot: &mut Watched) {
    let time = now();
    if copy_deadline(bot).is_some_and(|at| time >= at) {
        copies::failed(bot, shared, copies::STALLED);
    }
    if bot.patience.is_some_and(|at| time >= at) {
        bot.patience = None;
        if bot.exit.is_some() {
            bot.end(shared);
        } else {
            bot.output = None;
            bot.error = None;
        }
    }
    if bot.exit.is_some() || bot.output.is_some() || bot.error.is_some() || bot.copy_pending() {
        return;
    }
    let at = bot.record.ending().unwrap_or_else(now);
    if let Some(program) = &mut bot.program {
        let code = program.collect();
        let (kind, detail, by_bot) = exit_reason(code);
        bot.record.finish(kind, at, detail, by_bot);
        if code.is_some() {
            bot.program = None;
        } else {
            bot.patience = Some(now() + PATIENCE);
        }
    }
    if let Some(fenced) = &mut bot.fenced {
        fenced.finish(&mut bot.record, at);
    }
}

fn write_input(bot: &mut Watched) {
    let (Some(fd), Some(bytes)) = (&bot.input, bot.pending.front()) else {
        return;
    };
    match write(fd, &bytes[bot.offset..]) {
        Ok(size) => {
            bot.offset += size;
            bot.record.written(size);
            if bot.offset == bytes.len() {
                bot.pending.pop_front();
                bot.offset = 0;
            }
        }
        Err(Errno::AGAIN | Errno::INTR) => {}
        Err(_) => bot.close_input(),
    }
}

fn read_output(
    shared: &Shared,
    bot: &mut Watched,
    pipe: Pipe,
    fd: &std::os::fd::OwnedFd,
    chunk: &mut [u8],
) {
    let output = matches!(pipe, Pipe::Output);
    if output && bot.output.is_none() {
        return;
    }
    match read(fd, &mut *chunk) {
        Ok(size @ 1..) if output => {
            // Take the time after the read and under the lock that orders the facts.
            if bot.record.feed(&chunk[..size], now()) {
                bot.output = None;
                bot.end(shared);
            }
        }
        Ok(size @ 1..) => bot.record.keep_log(&chunk[..size]),
        Err(Errno::AGAIN | Errno::INTR) => {}
        _ if output => {
            bot.output = None;
            bot.record.end_output();
            if bot.record.ending().is_none() {
                let at = now();
                bot.record.mark_ending(at);
                bot.patience = Some(at + PATIENCE);
            }
        }
        _ => bot.error = None,
    }
}

#[cfg(test)]
fn sample_cpu(shared: &Shared) {
    let time = rustix::time::clock_gettime(rustix::time::ClockId::ThreadCPUTime);
    shared.cpu.store(
        time.tv_sec * 1_000_000_000 + time.tv_nsec,
        std::sync::atomic::Ordering::Relaxed,
    );
}

#[cfg(test)]
mod tests {
    #![allow(clippy::unwrap_used, reason = "test setup and assertions must succeed")]

    use rustix::pipe::{PipeFlags, pipe_with};

    use super::*;

    #[test]
    fn a_ready_file_is_read_once_per_turn() {
        let (reader, writer) = pipe_with(PipeFlags::CLOEXEC | PipeFlags::NONBLOCK).unwrap();
        assert_eq!(write(&writer, b"firstsecond").unwrap(), 11);
        let game = crate::watch::Match::new().unwrap();
        let mut bot = Watched::default();
        // Use a small chunk so the test works at any pipe capacity.
        read_output(&game.shared, &mut bot, Pipe::Error, &reader, &mut [0; 5]);
        assert_eq!(bot.record.log(), b"first");
        read_output(&game.shared, &mut bot, Pipe::Error, &reader, &mut [0; 6]);
        assert_eq!(bot.record.log(), b"firstsecond");
    }
}
