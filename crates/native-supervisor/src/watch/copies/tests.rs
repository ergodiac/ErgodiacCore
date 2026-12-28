#![allow(clippy::unwrap_used, reason = "test setup and assertions must succeed")]

use std::fs;
use std::path::PathBuf;
use std::time::Duration;

use super::*;
use crate::watch::Match;
use crate::watch::tests::{fact, plan};

struct Folder(PathBuf);

impl Folder {
    fn new(test: &str) -> Self {
        let path =
            std::env::temp_dir().join(format!("ergodiac-copy-{}-{test}", std::process::id()));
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
fn copies_keep_the_bytes_in_send_order() {
    let dir = Folder::new("order");
    let first = dir.0.join("first");
    let second = dir.0.join("second");
    let config = plan("cat >/dev/null");
    let mut game = Match::new().unwrap();
    let a = game.start_with_copy(&config, &first).unwrap();
    let b = game.start_with_copy(&config, &second).unwrap();
    a.send(b"first\n".to_vec(), false);
    b.send(b"other\n".to_vec(), false);
    a.send(vec![0, 255, b'\n'], true);
    b.send(b"last\n".to_vec(), false);
    assert_eq!(game.stop(Duration::from_secs(5)), &[false, false]);
    assert_eq!(fs::read(first).unwrap(), b"first\n\0\xff\n");
    assert_eq!(fs::read(second).unwrap(), b"other\nlast\n");
}

#[test]
fn an_existing_copy_prevents_start() {
    let dir = Folder::new("exists");
    let path = dir.0.join("copy");
    fs::write(&path, b"old").unwrap();
    let mut config = plan("touch ran");
    config.folder.clone_from(&dir.0);
    let mut game = Match::new().unwrap();
    let bot = game.start_with_copy(&config, &path).unwrap();
    let end = fact(&game, &bot);
    assert_eq!(end.kind, Kind::SupervisorFailed);
    assert_eq!(
        end.detail,
        "what a bot was sent cannot be kept in copy: File exists"
    );
    assert!(!dir.0.join("ran").exists());
    assert_eq!(fs::read(path).unwrap(), b"old");
}

#[test]
fn a_write_error_ends_the_bot() {
    let dir = Folder::new("full");
    let mut game = Match::new().unwrap();
    let bot = game
        .start_with_copy(&plan("exec sleep 30"), &dir.0.join("copy"))
        .unwrap();
    // An existing device cannot pass create_new. Replace the writer's file after it opens.
    let device = File::options().write(true).open("/dev/full").unwrap();
    game.shared
        .lock()
        .copies
        .as_ref()
        .unwrap()
        .send(Job::Open(0, device))
        .unwrap();
    bot.send(b"data\n".to_vec(), true);
    let end = fact(&game, &bot);
    assert_eq!(end.kind, Kind::SupervisorFailed);
    assert_eq!(
        end.detail,
        "what a bot was sent cannot be kept in copy: No space left on device"
    );
    assert_eq!(game.stop(Duration::from_secs(5)), &[false]);
}

fn hold_writer(game: &Match) -> Sender<()> {
    let (release, held) = mpsc::channel();
    game.shared
        .lock()
        .copies
        .as_ref()
        .unwrap()
        .send(Job::Hold(held))
        .unwrap();
    release
}

fn wait_for_exit(game: &Match, bot: &super::super::Bot) -> i64 {
    let until = super::super::after(Duration::from_secs(4));
    loop {
        let watched = game.shared.lock();
        let bot = &watched.bots[bot.seat];
        if bot.exit.is_none() {
            return bot.record.ending().unwrap();
        }
        drop(watched);
        assert!(game.now() < until);
        thread::sleep(Duration::from_millis(1));
    }
}

#[test]
fn an_ended_bot_cannot_wait_forever_for_a_copy() {
    let dir = Folder::new("held");
    let mut game = Match::new().unwrap();
    let bot = game
        .start_with_copy(&plan("read -r line"), &dir.0.join("copy"))
        .unwrap();
    let _release = hold_writer(&game);
    game.shared.lock().bots[bot.seat]
        .copy
        .as_mut()
        .unwrap()
        .patience = 650_000_000;
    bot.send(b"natural exit\n".to_vec(), false);
    let limit = game.now() + 3_000_000_000;
    let deadline = wait_for_exit(&game, &bot);
    let end = crate::watch::tests::fact_by(&game, &bot, deadline);
    assert_eq!(end.kind, Kind::SupervisorFailed, "{end:?}");
    assert!(end.detail.ends_with(STALLED));
    assert!(game.now() < limit);
}

#[test]
fn an_ended_bot_waiting_for_a_copy_is_not_forced() {
    use rustix::event::{PollFd, PollFlags, Timespec, poll};

    let dir = Folder::new("stop");
    let mut game = Match::new().unwrap();
    let bot = game
        .start_with_copy(&plan("read -r line"), &dir.0.join("copy"))
        .unwrap();
    let release = hold_writer(&game);
    let running = game.start(&plan("exec sleep 30")).unwrap();
    let running_exit = game.shared.lock().bots[running.seat].exit.clone().unwrap();
    bot.send(b"natural exit\n".to_vec(), false);
    let _ = wait_for_exit(&game, &bot);
    assert!(game.shared.lock().bots[bot.seat].copy_pending());
    thread::scope(|scope| {
        scope.spawn(move || {
            // The copy stays pending until stop has made its force decision.
            let mut fds = [PollFd::new(&running_exit, PollFlags::IN)];
            let timeout = Timespec::try_from(Duration::from_secs(5)).unwrap();
            assert_eq!(poll(&mut fds, Some(&timeout)).unwrap(), 1);
            drop(release);
        });
        assert_eq!(game.stop(Duration::ZERO), &[false, true]);
    });
}
