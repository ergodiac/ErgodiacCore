use std::ffi::OsStr;
use std::fs;
use std::io;
use std::os::fd::{AsFd, OwnedFd};
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};

use rustix::fs::{Access, AtFlags, CWD, OFlags, accessat, fcntl_setfl};
use rustix::io::Errno;
use rustix::pipe::{PipeFlags, pipe_with};
use rustix::process::{Pid, PidfdFlags, Resource, Rlimit, pidfd_open, prlimit};

use super::{Pipes, Plan, Program, Running, child_status, reap};

impl Program {
    /// Start a bot from a thread that lives as long as the match. The fence ends the bot when
    /// that thread exits.
    ///
    /// # Errors
    /// Returns an error for an invalid plan or a failure to start or set up the process.
    pub fn start(plan: &Plan) -> io::Result<(Self, Pipes)> {
        if plan.processes.is_some() {
            return Err(io::Error::new(
                io::ErrorKind::Unsupported,
                "the process limit field is for Windows",
            ));
        }
        if plan.group.as_ref().is_some_and(|group| {
            !group.file_name().is_some_and(|name| {
                let name = name.as_encoded_bytes();
                name.starts_with(b"ergodiac-") && name.ends_with(b".scope")
            })
        }) {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "invalid bot control group name",
            ));
        }

        let (first, rest) = plan.command.split_first().ok_or(Errno::INVAL)?;
        let folder = std::path::absolute(&plan.folder)?;
        let first = executable(first, &folder, plan)?;
        let mut command = if plan.own_session {
            // A process group leader would make setsid fork, losing the child's process number.
            check_executable(&first)?;
            let mut command = Command::new("/usr/bin/setsid");
            command.arg("--").arg(first);
            command
        } else {
            let mut command = Command::new(first);
            command.process_group(0);
            command
        };
        command
            .args(rest)
            .current_dir(folder)
            .env_clear()
            .envs(plan.environment.iter().map(|(key, value)| (key, value)));

        let (mut child, pipes) = spawn(command, plan)?;
        let pid = Pid::from_child(&child);
        match setup(pid, plan.memory_bytes) {
            Ok(pidfd) => Ok((
                Self {
                    running: Some(Running { child, pidfd }),
                    group: plan.group.clone(),
                },
                pipes,
            )),
            Err(error) => {
                drop(pipes);
                let _ = child.kill();
                reap(&mut child, plan.group.as_deref());
                Err(error.into())
            }
        }
    }
}

fn setup(pid: Pid, memory_bytes: Option<u64>) -> rustix::io::Result<OwnedFd> {
    let pidfd = pidfd_open(pid, PidfdFlags::empty())?;
    // Some kernels can open a pidfd but cannot use it with waitid.
    match child_status(pidfd.as_fd()) {
        Ok(_) | Err(Errno::CHILD) => (),
        Err(error) => return Err(error),
    }
    if let Some(size) = memory_bytes {
        let limit = Rlimit {
            current: Some(size),
            maximum: Some(size),
        };
        match prlimit(Some(pid), Resource::As, limit) {
            Ok(_) | Err(Errno::SRCH) => (),
            Err(error) => return Err(error),
        }
    }
    Ok(pidfd)
}

fn executable(first: &OsStr, folder: &Path, plan: &Plan) -> io::Result<PathBuf> {
    if first.is_empty() {
        return Err(Errno::NOENT.into());
    }
    if first.as_encoded_bytes().contains(&b'/') {
        return Ok(folder.join(first));
    }
    let path = plan
        .environment
        .iter()
        .rev()
        .find(|(key, _)| key == "PATH")
        .map(|(_, value)| value);
    let mut denied = None;
    for directory in path.into_iter().flat_map(std::env::split_paths) {
        let candidate = folder.join(directory).join(first);
        match check_executable(&candidate) {
            Ok(()) => return Ok(candidate),
            Err(error) => match error.kind() {
                io::ErrorKind::NotFound | io::ErrorKind::NotADirectory => (),
                io::ErrorKind::PermissionDenied => denied = Some(error),
                _ => return Err(error),
            },
        }
    }
    Err(denied.unwrap_or_else(|| Errno::NOENT.into()))
}

fn check_executable(path: &Path) -> io::Result<()> {
    accessat(CWD, path, Access::EXEC_OK, AtFlags::EACCESS)?;
    if fs::metadata(path)?.is_dir() {
        return Err(Errno::ACCESS.into());
    }
    Ok(())
}

fn nonblocking_pipe(input: bool) -> io::Result<(OwnedFd, OwnedFd)> {
    let (read, write) = pipe_with(PipeFlags::CLOEXEC)?;
    let (ours, theirs) = if input { (write, read) } else { (read, write) };
    fcntl_setfl(&ours, OFlags::NONBLOCK)?;
    Ok((ours, theirs))
}

fn spawn(mut command: Command, plan: &Plan) -> io::Result<(Child, Pipes)> {
    let (input, child_input) = nonblocking_pipe(true)?;
    let (output, child_output) = nonblocking_pipe(false)?;
    let (error, child_error) = nonblocking_pipe(false)?;
    command
        .args(&plan.arguments)
        .stdin(Stdio::from(child_input))
        .stdout(Stdio::from(child_output))
        .stderr(Stdio::from(child_error));
    Ok((
        command.spawn()?,
        Pipes {
            input,
            output,
            error,
        },
    ))
}
