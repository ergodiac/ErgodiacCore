use std::io::{self, Read};

use rustix::fs::OFlags;
use rustix::io::{Errno, pwrite, retry_on_intr};
use rustix::process::{
    Pid, Signal, WaitId, WaitIdOptions, kill_process_group, pidfd_send_signal, waitid,
};

use super::{Program, group_file};

impl Program {
    /// Check for exit without giving up the child's process number.
    pub fn has_ended(&self) -> bool {
        self.running
            .as_ref()
            .is_none_or(|running| matches!(running.status(), Ok(Some(_)) | Err(Errno::CHILD)))
    }

    /// Kill the program and its family, including when paused. Return at once.
    pub fn end(&mut self) {
        self.forced |= !self.has_ended();
        self.kill_tree();
    }

    /// Say whether `end` had to stop the program while it was still running.
    pub fn forced(&self) -> bool {
        self.forced
    }

    /// Collect an exited program and return its code, or the negative signal number.
    /// Return `None` while it is still running, or zero if the host collected it first.
    pub fn collect(&mut self) -> Option<i32> {
        if let Some(fd) = self.pidfd().filter(|_| self.has_ended()) {
            // The old process number is still ours while we kill the remaining children.
            self.kill_tree();
            self.code = match retry_on_intr(|| {
                waitid(
                    WaitId::PidFd(fd),
                    WaitIdOptions::EXITED | WaitIdOptions::NOHANG,
                )
            }) {
                Ok(Some(status)) => status
                    .exit_status()
                    .or_else(|| status.terminating_signal().map(|signal| -signal)),
                Err(Errno::CHILD) => Some(0),
                _ => return None,
            };
            self.running = None;
            self.freezer = None;
        }
        self.code
    }

    /// Pause the program and its family without waiting for them to stop.
    ///
    /// # Errors
    /// Returns an error if the signal or control file could not be used.
    pub fn pause(&mut self) -> io::Result<()> {
        if self.running.is_none() {
            return Ok(());
        }
        if self.group.is_none() {
            return self.group_signal(Signal::STOP);
        }
        if !self.freeze(b'1')? {
            self.launcher_signal(Signal::STOP)?;
            self.stopped_launcher = true;
            // The scope may have appeared between the first lookup and the signal.
            self.freeze(b'1')?;
        }
        Ok(())
    }

    /// Resume the program and its family without waiting for them to run.
    ///
    /// # Errors
    /// Returns an error if the signal or control file could not be used.
    pub fn resume(&mut self) -> io::Result<()> {
        if self.running.is_none() {
            return Ok(());
        }
        if self.group.is_none() {
            return self.group_signal(Signal::CONT);
        }
        let thawed = self.freeze(b'0');
        if self.stopped_launcher {
            self.launcher_signal(Signal::CONT)?;
            self.stopped_launcher = false;
        }
        thawed.map(|_| ())
    }

    /// Read the processor time used by the control group, if it still exists.
    pub fn cpu_ns(&self) -> Option<u64> {
        let file = group_file(self.group.as_ref()?, "cpu.stat", OFlags::RDONLY).ok()?;
        let mut text = String::new();
        file.take(4096).read_to_string(&mut text).ok()?;
        text.lines()
            .find_map(|line| line.strip_prefix("usage_usec "))?
            .parse::<u64>()
            .ok()?
            .checked_mul(1000)
    }

    fn launcher_signal(&self, signal: Signal) -> io::Result<()> {
        self.pidfd()
            .map_or(Ok(()), |fd| gone_ok(pidfd_send_signal(fd, signal)))
    }

    fn group_signal(&self, signal: Signal) -> io::Result<()> {
        let Some(running) = &self.running else {
            return Ok(());
        };
        match running.status() {
            Err(Errno::CHILD) => return Ok(()),
            result => {
                result?;
            }
        }
        let pid = Pid::from_child(&running.child);
        match kill_process_group(pid, signal) {
            Err(Errno::SRCH) => {
                // setsid may still be making the group.
                self.launcher_signal(signal)?;
                gone_ok(kill_process_group(pid, signal))
            }
            result => gone_ok(result),
        }
    }

    fn freeze(&mut self, value: u8) -> io::Result<bool> {
        if self.freezer.is_none() {
            let Some(group) = &self.group else {
                return Ok(false);
            };
            self.freezer = match group_file(group, "cgroup.freeze", OFlags::WRONLY) {
                Ok(file) => Some(file),
                Err(error) if error.kind() == io::ErrorKind::NotFound => return Ok(false),
                Err(error) => return Err(error),
            };
        }
        let Some(file) = &self.freezer else {
            return Ok(false);
        };
        match retry_on_intr(|| pwrite(file, &[value], 0)) {
            Ok(1) => Ok(true),
            Ok(_) => Err(io::ErrorKind::WriteZero.into()),
            Err(Errno::NOENT | Errno::NODEV) => Ok(false),
            Err(error) => Err(error.into()),
        }
    }
}

fn gone_ok(result: rustix::io::Result<()>) -> io::Result<()> {
    match result {
        Ok(()) | Err(Errno::SRCH) => Ok(()),
        Err(error) => Err(error.into()),
    }
}
