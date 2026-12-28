#![allow(clippy::unwrap_used, reason = "test setup and assertions must succeed")]

use std::io::Write;
use std::os::unix::process::CommandExt;
use std::process::{Command, Stdio};
use std::{env, fs};

use rustix::io::{Errno, fcntl_dupfd_cloexec};
use rustix::process::{PidfdFlags, Resource, Rlimit, getpgid, getsid, pidfd_open, prlimit};

use super::tests::{line, plan, program_pid, read_pipe, soon, within};
use super::*;
use rustix::process::kill_process;

fn state(pid: Pid) -> Option<char> {
    let text = fs::read_to_string(format!("/proc/{}/stat", pid.as_raw_pid())).ok()?;
    text.rsplit_once(") ")?.1.chars().next()
}

fn stopped(pid: Pid) {
    soon(|| (state(pid) == Some('T')).then_some(()));
}

#[test]
fn pause_resume_and_end_twice() {
    fn send<T: Send>() {}
    send::<Program>();
    let mut config = plan(&[
        "sh",
        "-c",
        r#"echo ready; read -r text; echo "$text"; read -r line"#,
    ]);
    config.memory_bytes = Some(128 << 20);
    let (mut program, pipes) = Program::start(&config).unwrap();
    let pid = program_pid(&program);
    let memory = config.memory_bytes;
    let limit = Rlimit {
        current: memory,
        maximum: memory,
    };
    assert_eq!(
        prlimit(Some(pid), Resource::As, limit).unwrap().current,
        memory
    );
    assert!(program.cpu_ns().is_none());
    assert_eq!(line(&pipes.output), "ready\n");
    assert!(!program.has_ended());
    assert_eq!(program.collect(), None);
    program.pause().unwrap();
    stopped(pid);
    rustix::io::write(&pipes.input, b"going\n").unwrap();
    assert_eq!(
        rustix::io::read(&pipes.output, &mut [0; 8]),
        Err(Errno::AGAIN)
    );
    program.resume().unwrap();
    assert_eq!(line(&pipes.output), "going\n");
    program.pause().unwrap();
    stopped(pid);
    program.end();
    program.end();
    soon(|| program.has_ended().then_some(()));
    assert_eq!(state(pid), Some('Z'));
    assert!(program.forced());
    assert_eq!(program.collect(), Some(-9));
    assert_eq!(program.collect(), Some(-9));
    assert!(program.pidfd().is_none());
}

struct Stranger(Child);

impl Stranger {
    fn join(group: Pid) -> Self {
        let _lock = start::spawn_lock();
        let child = Command::new("/bin/cat")
            .process_group(group.as_raw_pid())
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .unwrap();
        rustix::fs::fcntl_setfl(child.stdout.as_ref().unwrap(), OFlags::NONBLOCK).unwrap();
        Self(child)
    }

    fn echo(&mut self, text: &str) {
        self.0
            .stdin
            .as_mut()
            .unwrap()
            .write_all(text.as_bytes())
            .unwrap();
        assert_eq!(line(self.0.stdout.as_ref().unwrap()), text);
    }
}

impl Drop for Stranger {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

#[test]
fn collect_kills_the_family_and_leaves_later_members_alone() {
    let (mut program, pipes) =
        Program::start(&plan(&["sh", "-c", "read -r line; exit 23"])).unwrap();
    let group = program_pid(&program);
    let anchor = Stranger::join(group);
    rustix::io::write(&pipes.input, b"go\n").unwrap();
    soon(|| program.has_ended().then_some(()));
    assert_eq!(state(group), Some('Z'));
    assert_eq!(program.collect(), Some(23));
    assert!(!program.forced());
    let anchor_pid = Pid::from_child(&anchor.0);
    let dead = soon(|| {
        waitid(
            WaitId::Pid(anchor_pid),
            WaitIdOptions::EXITED | WaitIdOptions::NOHANG | WaitIdOptions::NOWAIT,
        )
        .unwrap()
    });
    assert_eq!(dead.terminating_signal(), Some(9));

    // The zombie anchor keeps the old group alive so that a new process can join it.
    let mut stranger = Stranger::join(group);
    let pid = Pid::from_child(&stranger.0);
    program.pause().unwrap();
    stranger.echo("still running\n");
    kill_process(pid, Signal::STOP).unwrap();
    stopped(pid);
    program.resume().unwrap();
    assert!(
        waitid(
            WaitId::Pid(pid),
            WaitIdOptions::CONTINUED | WaitIdOptions::NOHANG
        )
        .unwrap()
        .is_none()
    );
    program.end();
    drop(program);
    kill_process(pid, Signal::CONT).unwrap();
    stranger.echo("still there\n");
}

#[test]
fn exit_status_taken_by_the_host() {
    let (mut program, pipes) =
        Program::start(&plan(&["sh", "-c", "read -r line; exit 23"])).unwrap();
    let mut member = Stranger::join(program_pid(&program));
    rustix::io::write(&pipes.input, b"go\n").unwrap();
    let taken = soon(|| {
        waitid(
            WaitId::PidFd(program.pidfd().unwrap()),
            WaitIdOptions::EXITED | WaitIdOptions::NOHANG,
        )
        .unwrap()
    });
    assert_eq!(taken.exit_status(), Some(23));
    assert!(program.has_ended());
    program.pause().unwrap();
    member.echo("still running\n");
    program.end();
    assert!(!program.forced());
    assert_eq!(program.collect(), Some(0));
    assert_eq!(program.collect(), Some(0));
    drop(program);
    member.echo("still there\n");
}

#[test]
fn drop_kills_and_reaps_a_paused_child() {
    let (mut program, _pipes) = Program::start(&plan(&["sleep", "20"])).unwrap();
    let pid = program_pid(&program);
    let fd = fcntl_dupfd_cloexec(program.pidfd().unwrap(), 3).unwrap();
    program.pause().unwrap();
    stopped(pid);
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

fn systemd_environment(config: &mut Plan) {
    for name in ["XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS"] {
        if let Some(value) = env::var_os(name) {
            config.environment.push((name.into(), value));
        }
    }
}

fn user_slice() -> Option<PathBuf> {
    let mut config = plan(&[
        "systemctl",
        "--user",
        "show",
        "-p",
        "ControlGroup",
        "--value",
    ]);
    systemd_environment(&mut config);
    let slice = Program::start(&config)
        .ok()
        .and_then(|(mut program, pipes)| {
            (within(|| program.collect())? == 0).then_some(())?;
            let value = read_pipe(pipes.output, false);
            Some(
                Path::new("/sys/fs/cgroup")
                    .join(value.trim().strip_prefix('/')?)
                    .join("app.slice"),
            )
        });
    if slice.is_none() {
        let message = "the user's systemd does not answer";
        assert!(env::var_os("ERGODIAC_NEEDS_FENCE").is_none(), "{message}");
        eprintln!("{message}");
    }
    slice
}

fn scope_plan(slice: &Path, number: u8) -> Plan {
    let name = format!("ergodiac-{}-{number}.scope", std::process::id());
    let mut config = plan(&[
        "sh",
        "-c",
        "read -r gate; exec \"$@\"",
        "sh",
        "systemd-run",
        "--user",
        "--scope",
        "--quiet",
        &format!("--unit={name}"),
        "--slice=app.slice",
        "--",
        "/bin/sh",
        "-c",
        // No `$$` here: newer versions of systemd-run make one `$` of it.
        r#"setsid sh -c 'read -r pid _ </proc/self/stat; echo "$pid"; exec sleep 60' & read -r text; echo "$text"; read -r line"#,
    ]);
    config.group = Some(slice.join(name));
    config.own_session = true;
    systemd_environment(&mut config);
    config
}

fn frozen(group: &Path) {
    soon(|| {
        fs::read_to_string(group.join("cgroup.events"))
            .ok()?
            .lines()
            .any(|line| line == "frozen 1")
            .then_some(())
    });
}

struct ScopedChild(OwnedFd);

impl Drop for ScopedChild {
    fn drop(&mut self) {
        let _ = pidfd_send_signal(&self.0, Signal::KILL);
    }
}

#[test]
fn scope_controls_the_launcher_and_children_in_another_session() {
    let Some(slice) = user_slice() else { return };
    let config = scope_plan(&slice, 1);
    let group = config.group.as_ref().unwrap();
    let (mut program, pipes) = Program::start(&config).unwrap();
    let pid = program_pid(&program);
    program.pause().unwrap();
    stopped(pid);
    assert!(!group.exists());
    rustix::io::write(&pipes.input, b"go\n").unwrap();
    program.resume().unwrap();
    let child = Pid::from_raw(line(&pipes.output).trim().parse().unwrap()).unwrap();
    let _cleanup = ScopedChild(pidfd_open(child, PidfdFlags::empty()).unwrap());
    assert_eq!(getsid(Some(child)).unwrap(), child);
    assert_ne!(getpgid(Some(child)).unwrap(), getpgid(Some(pid)).unwrap());
    assert!(
        program
            .cpu_ns()
            .is_some_and(|ns| ns > 0 && ns.is_multiple_of(1000))
    );
    program.pause().unwrap();
    frozen(group);
    rustix::io::write(&pipes.input, b"resumed\n").unwrap();
    assert_eq!(
        rustix::io::read(&pipes.output, &mut [0; 8]),
        Err(Errno::AGAIN)
    );
    program.resume().unwrap();
    assert_eq!(line(&pipes.output), "resumed\n");
    program.pause().unwrap();
    frozen(group);
    program.end();
    assert_eq!(soon(|| program.collect()), -9);
    soon(|| state(child).is_none_or(|state| state == 'Z').then_some(()));
    soon(|| (!group.exists()).then_some(()));
    assert!(program.cpu_ns().is_none());

    let (mut program, _pipes) = Program::start(&scope_plan(&slice, 2)).unwrap();
    program.pause().unwrap();
    stopped(program_pid(&program));
    program.end();
    assert_eq!(soon(|| program.collect()), -9);
}
