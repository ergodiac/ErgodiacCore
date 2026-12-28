#![allow(clippy::unwrap_used, reason = "test setup and assertions must succeed")]

use std::sync::atomic::Ordering;

use rustix::process::{Pid, PidfdFlags, Signal, pidfd_open, pidfd_send_signal};

use super::*;
use crate::record::MAX_UNREAD;

const SECOND: i64 = 1_000_000_000;

pub(super) fn plan(script: &str) -> Plan {
    Plan {
        command: ["/bin/sh", "-c", script]
            .into_iter()
            .map(Into::into)
            .collect(),
        folder: "/".into(),
        environment: vec![("PATH".into(), "/usr/bin:/bin".into())],
        ..Plan::default()
    }
}

fn start(game: &mut Match, script: &str) -> Bot {
    game.start(&plan(script)).unwrap()
}

pub(super) fn fact_by(game: &Match, bot: &Bot, until: i64) -> Fact {
    let give_up = until + 5 * SECOND;
    loop {
        let seen = game.changes();
        if let Some(fact) = bot.poll(until) {
            return fact;
        }
        assert!(game.now() < give_up, "a reason never arrived");
        game.wait(seen, give_up.min(until.max(game.now() + SECOND)));
    }
}

pub(super) fn fact(game: &Match, bot: &Bot) -> Fact {
    fact_by(game, bot, game.now() + 5 * SECOND)
}

fn line(game: &Match, bot: &Bot, expected: &[u8]) -> i64 {
    let reply = fact(game, bot);
    assert_eq!(reply.kind, Kind::Reply, "{reply:?}");
    assert_eq!(reply.line, expected);
    reply.at
}

#[test]
fn replies_and_deadlines() {
    let mut game = Match::new().unwrap();
    let bots = [
        start(&mut game, "cat"),
        start(&mut game, "cat"),
        start(&mut game, "cat"),
    ];
    let mut last = game.now();
    for (bot, byte) in bots.iter().zip(b"abc") {
        assert_eq!(bot.poll(game.now() + 5 * SECOND), None);
        let deadline = game.now();
        bot.send(vec![*byte, b'\n'], true);
        assert_eq!(bot.poll(deadline), Some(Fact::new(Kind::Timeout, deadline)));
        let at = line(&game, bot, &[*byte]);
        assert!(at > last && at >= bot.started);
        last = at;
    }
    assert_eq!(game.stop(Duration::from_secs(5)), &[false; 3]);
    assert_eq!(game.stop(Duration::ZERO), &[false; 3]);
}

#[test]
fn a_flood_and_an_unread_pipe_leave_other_bots_free() {
    let mut game = Match::new().unwrap();
    let flood = start(&mut game, "echo ready; yes >&2");
    let blocked = start(&mut game, "echo ready; exec sleep 30");
    let other = start(&mut game, "cat");
    line(&game, &flood, b"ready");
    line(&game, &blocked, b"ready");
    blocked.send(vec![b'x'; MAX_UNREAD * 2], true);
    other.send(b"still here\n".to_vec(), true);
    line(&game, &other, b"still here");
    let at = game.now();
    let limit = blocked.poll(at).unwrap();
    assert_eq!(limit.kind, Kind::LimitExceeded);
    assert_eq!(blocked.judge_unread(at), Some(limit));
    let again = start(&mut game, "echo ready; exec sleep 30");
    line(&game, &again, b"ready");
    again.send(vec![b'x'; MAX_UNREAD * 2], false);
    assert_eq!(
        again.judge_unread(game.now()).unwrap().kind,
        Kind::LimitExceeded
    );
    flood.end();
    assert_eq!(game.stop(Duration::from_secs(5)), &[false; 4]);
}

#[test]
fn eof_waits_to_kill_and_the_watcher_sleeps() {
    let mut game = Match::new().unwrap();
    let bot = start(&mut game, "read -r line; exec 1>&-; exec sleep 30");
    thread::sleep(Duration::from_millis(150));
    bot.send(b"go\n".to_vec(), false);
    let end = fact(&game, &bot);
    assert_eq!(end.detail, "it ended with code -9");
    assert!(game.now() - end.at >= poll::PATIENCE);
    assert!(game.shared.cpu.load(Ordering::Relaxed) < 100_000_000);
    assert_eq!(game.stop(Duration::from_secs(1)), &[false]);
}

struct Escaped(OwnedFd);

impl Drop for Escaped {
    fn drop(&mut self) {
        let _ = pidfd_send_signal(&self.0, Signal::KILL);
    }
}

#[test]
fn a_lost_child_cannot_delay_the_final_fact() {
    let mut game = Match::new().unwrap();
    let bot = start(
        &mut game,
        "setsid sh -c 'echo $$; exec sleep 30' & read -r gate; exit 5",
    );
    let ready = fact(&game, &bot);
    assert_eq!(ready.kind, Kind::Reply);
    let pid = Pid::from_raw(std::str::from_utf8(&ready.line).unwrap().parse().unwrap()).unwrap();
    let _child = Escaped(pidfd_open(pid, PidfdFlags::empty()).unwrap());
    bot.send(b"go\n".to_vec(), false);
    assert_eq!(fact(&game, &bot).detail, "it ended with code 5");
}

#[test]
fn drains_before_exit_and_reports_signals_and_failed_starts() {
    let mut game = Match::new().unwrap();
    let bot = start(
        &mut game,
        "printf 'one\ntwo\npartial'; echo kept >&2; exit 23",
    );
    line(&game, &bot, b"one");
    line(&game, &bot, b"two");
    let end = fact(&game, &bot);
    assert_eq!(end.detail, "it ended with code 23");
    assert_eq!(fact(&game, &bot), end);
    assert_eq!(bot.take_log(), b"kept\n");
    let signal = start(&mut game, "kill -TERM $$");
    assert_eq!(fact(&game, &signal).detail, "it ended with code -15");
    let mut missing = plan("");
    missing.command[0] = "ergodiac-nonexistent-bot".into();
    let failed = game.start(&missing).unwrap();
    let end = fact(&game, &failed);
    assert_eq!(end.kind, Kind::NotStarted);
    assert!(end.by_bot);
}

#[test]
fn a_missing_fence_tool_is_not_the_bots_fault() {
    let mut game = Match::new().unwrap();
    let mut config = plan("");
    config.command[0] = "ergodiac-nonexistent-tool".into();
    config.group = Some("/ergodiac-test.scope".into());
    let bot = game.start(&config).unwrap();
    let end = fact(&game, &bot);
    assert_eq!(end.kind, Kind::NotStarted);
    assert!(!end.by_bot, "{end:?}");
    assert!(
        end.detail
            .starts_with("the fence needs a program that is not installed: ")
    );

    config.command[0] = "/".into();
    let bot = game.start(&config).unwrap();
    let end = fact(&game, &bot);
    assert_eq!(end.kind, Kind::NotStarted);
    assert!(end.by_bot, "{end:?}");
    assert_eq!(end.detail, "Permission denied");
}

#[test]
fn pause_resume_and_stop_with_force() {
    let mut game = Match::new().unwrap();
    let bot = start(
        &mut game,
        "echo ready; read -r line; echo \"$line\"; exec sleep 30",
    );
    line(&game, &bot, b"ready");
    bot.pause().unwrap();
    bot.send(b"go\n".to_vec(), true);
    assert_eq!(
        fact_by(&game, &bot, game.now() + 100_000_000).kind,
        Kind::Timeout
    );
    bot.resume().unwrap();
    line(&game, &bot, b"go");
    assert_eq!(game.stop(Duration::ZERO), &[true]);
    assert_eq!(fact(&game, &bot).detail, "it ended with code -9");
}

#[test]
fn watcher_panic_ends_every_live_bot() {
    let mut game = Match::new().unwrap();
    let bots = [
        start(&mut game, "echo ready; exec sleep 30"),
        start(&mut game, "echo ready; exec sleep 30"),
    ];
    for bot in &bots {
        line(&game, bot, b"ready");
    }
    game.shared.panic_watcher.store(true, Ordering::Relaxed);
    game.shared.wake();
    for bot in &bots {
        assert_eq!(fact(&game, bot).kind, Kind::SupervisorFailed);
    }
    let until = game.now() + 5 * SECOND;
    assert_eq!(game.stop(Duration::from_secs(2)), &[false, false]);
    assert!(game.now() < until);
    assert!(!game.shared.lock().bots.iter().any(Watched::live));
}
