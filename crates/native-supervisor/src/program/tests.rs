#![allow(clippy::unwrap_used, reason = "test setup and assertions must succeed")]

use std::io;
use std::os::unix::fs::PermissionsExt;
use std::thread;
use std::time::{Duration, Instant};
use std::{fs, path::PathBuf};

use rustix::fs::{OFlags, fcntl_getfl};
use rustix::io::{Errno, FdFlags, fcntl_getfd};
use rustix::process::{WaitIdStatus, getpgid, getsid};

use super::*;

pub(super) fn plan(words: &[&str]) -> Plan {
    Plan {
        command: words.iter().map(Into::into).collect(),
        folder: "/".into(),
        environment: vec![("PATH".into(), "/usr/bin:/bin".into())],
        ..Plan::default()
    }
}

pub(super) fn soon<T>(condition: impl FnMut() -> Option<T>) -> T {
    within(condition).unwrap_or_else(|| panic!("condition did not hold in 20 seconds"))
}

pub(super) fn within<T>(mut condition: impl FnMut() -> Option<T>) -> Option<T> {
    let until = Instant::now() + Duration::from_secs(20);
    loop {
        if let Some(value) = condition() {
            return Some(value);
        }
        if Instant::now() >= until {
            return None;
        }
        thread::sleep(Duration::from_millis(1));
    }
}

fn exit(program: &Program) -> WaitIdStatus {
    soon(|| program.running.as_ref().unwrap().status().unwrap())
}

pub(super) fn line(fd: impl AsFd) -> String {
    let line = read_pipe(fd, true);
    assert!(
        line.ends_with('\n'),
        "the pipe closed before the line arrived"
    );
    line
}

fn read_pipe(fd: impl AsFd, line: bool) -> String {
    let mut bytes = Vec::new();
    soon(|| {
        let mut chunk = [0; 1024];
        match rustix::io::read(&fd, &mut chunk) {
            Ok(0) => return Some(()),
            Ok(size) => bytes.extend_from_slice(&chunk[..size]),
            Err(Errno::AGAIN | Errno::INTR) => (),
            Err(error) => panic!("{error}"),
        }
        (line && bytes.ends_with(b"\n")).then_some(())
    });
    String::from_utf8(bytes).unwrap()
}

#[test]
fn pipes_environment_and_session() {
    let mut config = plan(&[
        "sh",
        "-c",
        "echo $$; read -r text; echo \"$text\"; echo log >&2; exit 7",
    ]);
    config.own_session = true;
    let (program, pipes) = Program::start(&config).unwrap();
    let pid = program_pid(&program);
    assert_eq!(
        line(&pipes.output).trim().parse::<i32>().unwrap(),
        pid.as_raw_pid()
    );
    assert_eq!(getsid(Some(pid)).unwrap(), pid);
    assert_ne!(getsid(None).unwrap(), pid);
    assert!(
        fcntl_getfd(program.pidfd().unwrap())
            .unwrap()
            .contains(FdFlags::CLOEXEC)
    );
    for fd in [&pipes.input, &pipes.output, &pipes.error] {
        assert!(fcntl_getfd(fd).unwrap().contains(FdFlags::CLOEXEC));
        assert!(fcntl_getfl(fd).unwrap().contains(OFlags::NONBLOCK));
    }
    assert_eq!(rustix::io::write(&pipes.input, b"hello\n").unwrap(), 6);
    assert_eq!(line(&pipes.output), "hello\n");
    assert_eq!(line(&pipes.error), "log\n");
    assert_eq!(exit(&program).exit_status(), Some(7));

    let mut config = plan(&["/usr/bin/env"]);
    config.environment = vec![("ONLY".into(), "value".into())];
    let (program, pipes) = Program::start(&config).unwrap();
    let pid = program_pid(&program);
    assert_eq!(getpgid(Some(pid)).unwrap(), pid);
    assert_eq!(getsid(Some(pid)).unwrap(), getsid(None).unwrap());
    exit(&program);
    assert_eq!(read_pipe(pipes.output, false), "ONLY=value\n");
}

pub(super) fn program_pid(program: &Program) -> Pid {
    Pid::from_child(&program.running.as_ref().unwrap().child)
}

struct TestFolder(PathBuf);

impl TestFolder {
    fn new(name: &str) -> Self {
        let folder = std::env::temp_dir().join(format!("ergodiac-{}-{name}", std::process::id()));
        fs::create_dir(&folder).unwrap();
        Self(folder)
    }
}

impl Drop for TestFolder {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

#[test]
fn spawn_errno_and_plan_validation() {
    let folder = TestFolder::new("errno");
    let mut config = plan(&["bot"]);
    config.folder.clone_from(&folder.0);
    config.environment = vec![("PATH".into(), ".".into())];
    let errno = |config: &Plan| Program::start(config).unwrap_err().raw_os_error();
    for session in [false, true] {
        config.own_session = session;
        assert_eq!(errno(&config), Some(Errno::NOENT.raw_os_error()));
    }
    let file = folder.0.join("bot");
    fs::write(&file, "exit 42\n").unwrap();
    assert_eq!(errno(&config), Some(Errno::ACCESS.raw_os_error()));
    fs::set_permissions(&file, fs::Permissions::from_mode(0o700)).unwrap();
    config.own_session = false;
    assert_eq!(errno(&config), Some(Errno::NOEXEC.raw_os_error()));
    fs::write(file, "#!/bin/sh\nexit 42\n").unwrap();
    let (program, _) = Program::start(&config).unwrap();
    assert_eq!(exit(&program).exit_status(), Some(42));
    config.group = Some("invalid.scope".into());
    assert_eq!(
        Program::start(&config).unwrap_err().kind(),
        io::ErrorKind::InvalidInput
    );
    config.group = None;
    config.processes = Some(1);
    assert_eq!(
        Program::start(&config).unwrap_err().kind(),
        io::ErrorKind::Unsupported
    );
}

#[test]
fn dropping_a_program_collects_it() {
    use rustix::io::fcntl_dupfd_cloexec;
    let (program, _pipes) = Program::start(&plan(&["sleep", "20"])).unwrap();
    let fd = fcntl_dupfd_cloexec(program.pidfd().unwrap(), 3).unwrap();
    drop(program);
    assert_eq!(
        waitid(
            WaitId::PidFd(fd.as_fd()),
            WaitIdOptions::EXITED | WaitIdOptions::NOHANG
        )
        .unwrap_err(),
        Errno::CHILD
    );
}
