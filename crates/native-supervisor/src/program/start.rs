use std::ffi::OsStr;
use std::fs::{self, File};
use std::io::{self, Seek, Write};
use std::os::fd::{AsFd, AsRawFd, OwnedFd};
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::{Mutex, MutexGuard, PoisonError};

use rustix::fs::{Access, AtFlags, CWD, MemfdFlags, OFlags, accessat, fcntl_setfl, memfd_create};
use rustix::io::{Errno, FdFlags, fcntl_dupfd_cloexec, fcntl_setfd};
use rustix::pipe::{PipeFlags, pipe_with};
use rustix::process::{Pid, PidfdFlags, Resource, Rlimit, Signal, WaitId, pidfd_open, prlimit};

use super::{Pipes, Plan, Program, Running, child_status, reap};

static SPAWN: Mutex<()> = Mutex::new(());

pub(super) fn spawn_lock() -> MutexGuard<'static, ()> {
    SPAWN.lock().unwrap_or_else(PoisonError::into_inner)
}

/// Check that the process has no inheritable descriptors above standard error.
///
/// # Errors
/// Returns an error if a descriptor would leak or the check could not be made.
pub fn check_inherited_fds() -> io::Result<()> {
    let _lock = spawn_lock();
    check_fds()
}

fn check_fds() -> io::Result<()> {
    for entry in fs::read_dir("/proc/self/fdinfo")? {
        let entry = entry?;
        let name = entry.file_name();
        if name
            .to_str()
            .and_then(|s| s.parse::<u32>().ok())
            .is_none_or(|fd| fd <= 2)
        {
            continue;
        }
        let info = match fs::read_to_string(entry.path()) {
            Ok(info) => info,
            Err(error) if error.kind() == io::ErrorKind::NotFound => continue,
            Err(error) => return Err(error),
        };
        let flags = info
            .lines()
            .find_map(|line| line.strip_prefix("flags:"))
            .and_then(|flags| u64::from_str_radix(flags.trim(), 8).ok())
            .ok_or_else(|| {
                io::Error::other("cannot read descriptor flags from /proc/self/fdinfo")
            })?;
        if flags & u64::from(OFlags::CLOEXEC.bits()) == 0 {
            return Err(io::Error::other(format!(
                "file descriptor {} would leak to the bot",
                name.display()
            )));
        }
    }
    Ok(())
}

fn check_sigchld() -> io::Result<()> {
    let status = fs::read_to_string("/proc/thread-self/status")?;
    let ignored = status
        .lines()
        .find_map(|line| line.strip_prefix("SigIgn:"))
        .and_then(|mask| u64::from_str_radix(mask.trim(), 16).ok())
        .ok_or_else(|| {
            io::Error::other("cannot read ignored signals from /proc/thread-self/status")
        })?;
    if ignored & (1 << (Signal::CHILD.as_raw() - 1)) != 0 {
        // The kernel would reap the leader and could release its process group number
        // before we can safely signal the children in that group.
        return Err(io::Error::other(
            "the program that runs the match ignores SIGCHLD, so the end of a bot cannot be followed. \
             Restore the default action before the match.",
        ));
    }
    Ok(())
}

impl Program {
    /// Start a bot from a thread that lives as long as the match. The fence ends the bot when
    /// that thread exits.
    ///
    /// The caller must keep unrelated descriptors close-on-exec and leave the child's exit
    /// status to this object. This includes keeping SIGCHLD configured so the kernel leaves
    /// exited children to be reaped. Other code that spawns processes must be kept out of
    /// this call while it makes the bot's own files inheritable.
    ///
    /// # Errors
    /// Returns an error for an invalid plan or a failure to start or set up the process.
    pub fn start(plan: &Plan) -> io::Result<(Self, Pipes)> {
        Self::start_program(plan, true)
    }

    pub(crate) fn start_systemctl(plan: &Plan) -> io::Result<(Self, Pipes)> {
        // Safe Command cannot close arbitrary descriptors in the child before exec.
        // The trusted systemctl may therefore inherit descriptors the host leaves open
        // across exec. Keep the spawn lock so it cannot inherit the bot's own files.
        Self::start_program(plan, false)
    }

    fn start_program(plan: &Plan, check_descriptors: bool) -> io::Result<(Self, Pipes)> {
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

        let (mut child, pipes, status) = spawn(command, plan, check_descriptors)?;
        let pid = Pid::from_child(&child);
        match setup(pid, plan.memory_bytes) {
            Ok(pidfd) => Ok((
                Self {
                    running: Some(Running { child, pidfd }),
                    status,
                    status_match: 0,
                    group: plan.group.clone(),
                    freezer: None,
                    stopped_launcher: false,
                    forced: false,
                    code: None,
                },
                pipes,
            )),
            Err(error) => {
                drop((pipes, status));
                let _ = child.kill();
                reap(&WaitId::Pid(pid), pid, plan.group.as_deref());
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

fn give(
    command: &mut Command,
    files: &mut Vec<OwnedFd>,
    option: &OsStr,
    mut fd: OwnedFd,
) -> io::Result<()> {
    if fd.as_raw_fd() <= 2 {
        fd = fcntl_dupfd_cloexec(&fd, 3)?;
    }
    command.arg(option).arg(fd.as_raw_fd().to_string());
    files.push(fd);
    Ok(())
}

fn spawn(
    mut command: Command,
    plan: &Plan,
    check_descriptors: bool,
) -> io::Result<(Child, Pipes, Option<File>)> {
    let mut inherited = Vec::new();
    for (option, bytes) in &plan.files {
        let mut file = File::from(memfd_create("ergodiac", MemfdFlags::CLOEXEC)?);
        file.write_all(bytes)?;
        file.rewind()?;
        give(&mut command, &mut inherited, option, file.into())?;
    }
    let status = if let Some(option) = &plan.status {
        let (read, write) = nonblocking_pipe(false)?;
        give(&mut command, &mut inherited, option, write)?;
        Some(File::from(read))
    } else {
        None
    };
    let (input, child_input) = nonblocking_pipe(true)?;
    let (output, child_output) = nonblocking_pipe(false)?;
    let (error, child_error) = nonblocking_pipe(false)?;
    command
        .args(&plan.arguments)
        .stdin(Stdio::from(child_input))
        .stdout(Stdio::from(child_output))
        .stderr(Stdio::from(child_error));

    let _lock = spawn_lock();
    let child = (|| {
        check_sigchld()?;
        if check_descriptors {
            check_fds()?;
        }
        for fd in &inherited {
            fcntl_setfd(fd, FdFlags::empty())?;
        }
        command.spawn()
    })();
    // Another spawn must see neither these inheritable files nor the child's pipe ends.
    drop(inherited);
    drop(command);
    Ok((
        child?,
        Pipes {
            input,
            output,
            error,
        },
        status,
    ))
}
