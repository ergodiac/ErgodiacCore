//! Start a program on Linux and keep ownership of its process number.

use std::ffi::OsString;
use std::fs::File;
use std::io::{self, Write};
use std::os::fd::{AsFd, BorrowedFd, OwnedFd};
use std::path::{Path, PathBuf};
use std::process::Child;

use rustix::fs::{Mode, OFlags, open};
use rustix::io::retry_on_intr;
use rustix::process::{
    Pid, Signal, WaitId, WaitIdOptions, WaitIdStatus, kill_process_group, pidfd_send_signal, waitid,
};

mod start;
#[cfg(test)]
mod tests;

/// The data needed to start one program.
#[derive(Clone, Debug, Default)]
pub struct Plan {
    /// The program and its first arguments.
    pub command: Vec<OsString>,
    /// The working folder.
    pub folder: PathBuf,
    /// The entire environment of the program, including its search path.
    pub environment: Vec<(OsString, OsString)>,
    /// The final arguments to the program.
    pub arguments: Vec<OsString>,
    /// Put the program in a new session.
    pub own_session: bool,
    /// The control group of a fenced program.
    pub group: Option<PathBuf>,
    /// The address space limit of a plain program.
    pub memory_bytes: Option<u64>,
    /// A Windows process limit, which Linux plans must leave unset.
    pub processes: Option<u32>,
}

/// The supervisor's nonblocking ends of the three standard pipes.
#[derive(Debug)]
pub struct Pipes {
    /// Write to the program's standard input.
    pub input: OwnedFd,
    /// Read the program's standard output.
    pub output: OwnedFd,
    /// Read the program's standard error.
    pub error: OwnedFd,
}

/// A child whose exit status belongs to this object.
#[derive(Debug)]
pub struct Program {
    running: Option<Running>,
    group: Option<PathBuf>,
}

#[derive(Debug)]
struct Running {
    child: Child,
    pidfd: OwnedFd,
}

impl Running {
    fn status(&self) -> rustix::io::Result<Option<WaitIdStatus>> {
        child_status(self.pidfd.as_fd())
    }
}

fn child_status(fd: BorrowedFd<'_>) -> rustix::io::Result<Option<WaitIdStatus>> {
    retry_on_intr(|| {
        waitid(
            WaitId::PidFd(fd),
            WaitIdOptions::EXITED | WaitIdOptions::NOWAIT | WaitIdOptions::NOHANG,
        )
    })
}

impl Program {
    /// The process handle that becomes readable when the child exits.
    pub fn pidfd(&self) -> Option<BorrowedFd<'_>> {
        self.running.as_ref().map(|running| running.pidfd.as_fd())
    }

    fn kill_tree(&self) {
        if let Some(running) = &self.running {
            let _ = pidfd_send_signal(&running.pidfd, Signal::KILL);
            // A host that reaped this child may have released its number.
            let pid = running
                .status()
                .ok()
                .map(|_| Pid::from_child(&running.child));
            kill_family(pid, self.group.as_deref());
        }
    }
}

fn kill_family(pid: Option<Pid>, group: Option<&Path>) {
    if let Some(pid) = pid {
        let _ = kill_process_group(pid, Signal::KILL);
    }
    if let Some(group) = group {
        let _ = group_file(group, "cgroup.kill", OFlags::WRONLY)
            .and_then(|mut file| file.write_all(b"1"));
    }
}

fn group_file(group: &Path, name: &str, access: OFlags) -> io::Result<File> {
    Ok(open(
        group.join(name),
        access | OFlags::CLOEXEC | OFlags::NONBLOCK,
        Mode::empty(),
    )?
    .into())
}

fn reap(child: &mut Child, group: Option<&Path>) {
    let pid = Pid::from_child(child);
    let status = retry_on_intr(|| {
        waitid(
            WaitId::Pid(pid),
            WaitIdOptions::EXITED | WaitIdOptions::NOWAIT,
        )
    });
    // Kill the family while the dead child still owns its process number.
    kill_family(status.ok().map(|_| pid), group);
    let _ = child.wait();
}

impl Drop for Program {
    fn drop(&mut self) {
        self.kill_tree();
        if let Some(running) = &mut self.running {
            reap(&mut running.child, self.group.as_deref());
        }
    }
}
