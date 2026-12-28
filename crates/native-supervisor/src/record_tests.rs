use crate::facts::{Fact, Kind};
use crate::lines::{EXTRA_LINES, Line, MAX_LINE};
use crate::record::{MAX_LOG, MAX_UNREAD, Record};

#[test]
fn line_boundaries_and_end_of_output() {
    let mut record = Record::default();
    let edge = vec![b'x'; MAX_LINE - 1];
    assert!(!record.feed(&edge, 1));
    assert!(!record.feed(b"\n", 2));
    assert!(!record.feed(&edge, 3));
    assert!(!record.feed(b"x", 4));
    let mut reply = Fact::new(Kind::Reply, 2);
    reply.line = edge;
    assert_eq!(record.poll(4, 4), Some(reply));
    assert_eq!(record.poll(4, 4), Some(Fact::new(Kind::TooLong, 4)));
    assert!(!record.feed(b"xx\n\xff\npartial", 5));
    record.end_output();
    let mut reply = Fact::new(Kind::Reply, 5);
    reply.line = vec![0xff];
    assert_eq!(record.poll(5, 5), Some(reply));
    assert_eq!(record.poll(5, 5), Some(Fact::new(Kind::Timeout, 5)));
}

#[test]
fn line_allowance() {
    let mut record = Record::default();
    assert!(!record.feed(&[b'\n'; EXTRA_LINES], 0));
    record.asked();
    assert!(!record.feed(b"\n", 1));
    assert!(record.feed(&vec![0; MAX_LINE], 2));
    record.asked();
    assert!(record.feed(b"\nok\n", 3));
    for _ in 0..=EXTRA_LINES {
        assert_eq!(record.poll(3, 3).map(|fact| fact.kind), Some(Kind::Reply));
    }
    let mut limit = Fact::new(Kind::LimitExceeded, 2);
    limit.detail = "it wrote too much".into();
    assert_eq!(record.poll(3, 3), Some(limit));
}

#[test]
fn poll_deadline_table() {
    let deadline = 10;
    let states = [None, Some(Kind::Reply), Some(Kind::Exited)];
    for at in [9, 10, 11] {
        for now in [9, 10, 11] {
            for kind in states {
                let mut record = Record::default();
                match kind {
                    Some(Kind::Reply) => record.add(Line::Reply(Vec::new()), at),
                    Some(kind) => record.finish(kind, at, "", true),
                    None => {
                        record.mark_ending(at);
                        record.mark_ending(12);
                        assert_eq!(record.ending(), Some(at));
                    }
                }
                let expected = match kind {
                    _ if at <= deadline => kind.map(|kind| Fact::new(kind, at)),
                    _ if now < deadline => None,
                    _ => Some(Fact::new(Kind::Timeout, deadline)),
                };
                let actual = record.poll(deadline, now);
                assert_eq!(actual, expected, "{kind:?}, {at}, {now}");
                if at > deadline {
                    assert_eq!(record.poll(at, at), kind.map(|kind| Fact::new(kind, at)));
                }
            }
        }
    }
}

#[test]
fn unread_bytes_and_log() {
    let mut record = Record::default();
    record.sent(MAX_UNREAD + 1);
    record.written(1);
    assert_eq!(record.judge_unread(0), None);
    record.sent(1);
    assert_eq!(record.poll(1, 0), None);
    let mut limit = Fact::new(Kind::LimitExceeded, 1);
    limit.detail = "it did not read what it was sent".into();
    assert_eq!(record.poll(1, 1), Some(limit.clone()));
    record.finish(Kind::Exited, 2, "it ended with code 0", false);
    assert_eq!(record.poll(2, 2), Some(limit));

    record.keep_log(b"a");
    record.keep_log(&vec![b'b'; MAX_LOG]);
    record.keep_log(b"c");
    assert_eq!(record.log().len(), MAX_LOG);
    assert_eq!(record.log()[0], b'a');
    assert!(record.log()[1..].iter().all(|&byte| byte == b'b'));
}
