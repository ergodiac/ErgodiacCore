#![allow(clippy::unwrap_used, reason = "test setup and assertions must succeed")]

use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};

use super::*;
use crate::watch::Match;
use crate::watch::tests::{fact, plan};

#[test]
fn reasons_follow_systemd_and_the_fence() {
    assert_eq!(
        interpret("Result=oom-kill\nActiveState=failed\n"),
        Answer {
            final_state: true,
            failed: true,
            oom: true
        }
    );
    assert!(interpret("ActiveState=inactive").final_state);
    assert!(!interpret("ActiveState=active\nResult=success").final_state);

    let reason = |limit, forced, log: &[u8]| {
        Report {
            limit,
            forced,
            ran: false,
            code: Some(-9),
        }
        .reason(log)
    };
    assert_eq!(reason(Ok(true), true, b"").0, Kind::LimitExceeded);
    assert_eq!(
        reason(Err("no answer".into()), false, b""),
        (Kind::NotStarted, "no answer".into(), false)
    );
    assert_eq!(
        reason(Ok(false), false, b"bwrap: execvp x\xff \n"),
        (Kind::NotStarted, "bwrap: execvp x\u{fffd}".into(), true)
    );
    assert_eq!(
        reason(Ok(false), false, b"  "),
        (Kind::NotStarted, "the fence ended".into(), false)
    );
    assert_eq!(reason(Ok(false), false, &[b'x'; 310]).1.len(), 300);
    assert_eq!(
        reason(Ok(false), true, b""),
        (Kind::Exited, "it ended with code -9".into(), true)
    );
}

struct Folder(PathBuf);

impl Folder {
    fn new(test: &str) -> Self {
        let path =
            std::env::temp_dir().join(format!("ergodiac-systemd-{}-{test}", std::process::id()));
        fs::create_dir(&path).unwrap();
        Self(path)
    }
}

impl Drop for Folder {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

#[test]
fn a_broken_limit_is_forgotten_if_the_reason_comes_before_the_end() {
    let dir = Folder::new("early");
    let ctl = dir.0.join("systemctl");
    fs::write(
        &ctl,
        "#!/bin/sh\necho \"$2\" >> asked\nstate=active\n[ \"$(wc -l < asked)\" -gt 1 ] && state=failed\n\
         printf 'ActiveState=%s\\nResult=oom-kill\\n' \"$state\"\n",
    )
    .unwrap();
    fs::set_permissions(&ctl, fs::Permissions::from_mode(0o700)).unwrap();
    let mut path = dir.0.clone().into_os_string();
    path.push(":/usr/bin:/bin");
    let mut config = Plan {
        folder: dir.0.clone(),
        environment: vec![("PATH".into(), path)],
        ..Plan::default()
    };
    assert_eq!(broken_limit(&mut config, "x.scope".as_ref()), Ok(true));
    let asked = fs::read_to_string(dir.0.join("asked")).unwrap();
    assert_eq!(asked, "show\nshow\nreset-failed\n");
}

#[test]
fn a_scope_can_fail_late_and_lose_its_memory_limit_result() {
    let dir = Folder::new("late");
    let ctl = dir.0.join("systemctl");
    fs::write(
        &ctl,
        "#!/bin/sh\necho \"$2\" >> asked\ncase \"$(wc -l < asked)\" in\n\
         1) printf 'ActiveState=active\\nResult=oom-kill\\n';;\n\
         2) sleep 0.8; printf 'ActiveState=active\\nResult=success\\n';;\n\
         3) printf 'ActiveState=failed\\nResult=success\\n';;\nesac\n",
    )
    .unwrap();
    fs::set_permissions(&ctl, fs::Permissions::from_mode(0o700)).unwrap();
    let mut path = dir.0.clone().into_os_string();
    path.push(":/usr/bin:/bin");
    let mut config = Plan {
        folder: dir.0.clone(),
        environment: vec![("PATH".into(), path)],
        ..Plan::default()
    };
    assert_eq!(broken_limit(&mut config, "x.scope".as_ref()), Ok(true));
    let asked = fs::read_to_string(dir.0.join("asked")).unwrap();
    assert_eq!(asked, "show\nshow\nshow\nreset-failed\n");
}

#[test]
fn a_retry_cut_short_keeps_the_result_already_seen() {
    let dir = Folder::new("patience");
    let ctl = dir.0.join("systemctl");
    fs::write(
        &ctl,
        "#!/bin/sh\nif [ -e asked ]; then\n\
         /bin/sleep 2.9; printf 'ActiveState=inactive\\nResult=success\\n'\n\
         else\n: > asked; /bin/sleep 0.25; printf 'ActiveState=active\\nResult=%s\\n' \"$RESULT\"\n\
         fi\n",
    )
    .unwrap();
    fs::set_permissions(&ctl, fs::Permissions::from_mode(0o700)).unwrap();
    for (result, oom) in [("oom-kill", true), ("success", false)] {
        let mut config = Plan {
            folder: dir.0.clone(),
            environment: vec![
                ("PATH".into(), dir.0.clone().into()),
                ("RESULT".into(), result.into()),
            ],
            ..Plan::default()
        };
        assert_eq!(broken_limit(&mut config, "x.scope".as_ref()), Ok(oom));
        fs::remove_file(dir.0.join("asked")).unwrap();
    }
}

#[test]
fn hung_systemctl_does_not_hold_up_another_bot() {
    let dir = Folder::new("hung");
    let ctl = dir.0.join("systemctl");
    let marker = dir.0.join("asked");
    fs::write(
        &ctl,
        "#!/bin/sh\nprintf '%s\\n' \"$$\" > \"$MARK\"\nexec /bin/sleep 30\n",
    )
    .unwrap();
    fs::set_permissions(&ctl, fs::Permissions::from_mode(0o700)).unwrap();
    let mut config = plan("exit 7");
    config.environment = vec![
        ("PATH".into(), dir.0.clone().into()),
        ("MARK".into(), marker.clone().into()),
    ];
    config.group = Some(dir.0.join("ergodiac-no-group.scope"));
    let mut game = Match::new().unwrap();
    let bot = game.start(&config).unwrap();
    let other = game.start(&plan("cat")).unwrap();
    let until = after(Duration::from_secs(5));
    while !marker.is_file() {
        assert!(now() < until, "systemctl was never started");
        thread::sleep(RETRY);
    }
    let deadline = after(Duration::from_millis(1500));
    other.send(b"still watching\n".to_vec(), true);
    let reply = crate::watch::tests::fact_by(&game, &other, deadline);
    assert_eq!(reply.kind, Kind::Reply, "{reply:?}");
    assert_eq!(reply.line, b"still watching");
    let end = fact(&game, &bot);
    assert_eq!(end.kind, Kind::NotStarted);
    assert!(!end.by_bot);
    assert!(end.detail.contains("systemctl took more than 3 seconds"));
    assert_eq!(bot.cpu_ns(), None);
}

#[test]
fn reports_the_end_of_a_real_scope() {
    let mut config = plan("");
    for name in ["XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS"] {
        if let Some(value) = std::env::var_os(name) {
            config.environment.push((name.into(), value));
        }
    }
    let args = [
        "show".as_ref(),
        "-p".as_ref(),
        "ControlGroup".as_ref(),
        "--value".as_ref(),
    ];
    let group = systemctl(&mut config, &args, after(DEADLINE));
    let Some(slice) = group
        .as_ref()
        .ok()
        .and_then(|text| text.trim().strip_prefix('/'))
    else {
        let message = "the user's systemd does not answer";
        assert!(
            std::env::var_os("ERGODIAC_NEEDS_FENCE").is_none(),
            "{message}"
        );
        eprintln!("{message}");
        return;
    };
    let unit = format!("ergodiac-watch-{}.scope", std::process::id());
    config.group = Some(
        Path::new("/sys/fs/cgroup")
            .join(slice)
            .join("app.slice")
            .join(&unit),
    );
    config.command = [
        "systemd-run",
        "--user",
        "--scope",
        "--quiet",
        "--unit",
        &unit,
        "--slice=app.slice",
        "--",
        "/bin/echo",
        "in the scope",
    ]
    .into_iter()
    .map(Into::into)
    .collect();
    let mut game = Match::new().unwrap();
    let bot = game.start(&config).unwrap();
    assert_eq!(fact(&game, &bot).line, b"in the scope");
    let end = fact(&game, &bot);
    assert_eq!(end.kind, Kind::Exited, "{end:?}");
    assert_eq!(end.detail, "it ended with code 0");
    assert_eq!(bot.cpu_ns(), None);
}

#[test]
fn cpu_time_outlives_the_final_fact_while_the_group_exists() {
    let dir = Folder::new("cpu");
    let ctl = dir.0.join("systemctl");
    fs::write(
        &ctl,
        "#!/bin/sh\nprintf 'ActiveState=inactive\\nResult=success\\n'\n",
    )
    .unwrap();
    fs::set_permissions(ctl, fs::Permissions::from_mode(0o700)).unwrap();
    let group = dir.0.join("ergodiac-cpu.scope");
    fs::create_dir(&group).unwrap();
    fs::write(group.join("cpu.stat"), "usage_usec 123\n").unwrap();
    let mut config = plan("exit 0");
    config.environment = vec![("PATH".into(), dir.0.clone().into())];
    config.group = Some(group.clone());
    let mut game = Match::new().unwrap();
    let bot = game.start(&config).unwrap();
    assert_eq!(fact(&game, &bot).kind, Kind::Exited);
    assert_eq!(bot.cpu_ns(), Some(123_000));
    fs::remove_dir_all(group).unwrap();
    assert_eq!(bot.cpu_ns(), None);
}
