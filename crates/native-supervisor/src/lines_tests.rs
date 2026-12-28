use proptest::prelude::*;

use crate::lines::{EXTRA_LINES, Line, Lines, MAX_LINE, MAX_THROWN};

fn reference(output: &[u8], ask: Option<usize>) -> (Vec<Line>, bool) {
    let mut found = Vec::new();
    let mut thrown = 0;
    let mut start = 0;
    for part in output.split_inclusive(|&byte| byte == b'\n') {
        let whole = part.strip_suffix(b"\n");
        let line = whole.unwrap_or(part);
        let long = line.len() >= MAX_LINE;
        if !long && whole.is_none() {
            break;
        }
        let at = start + line.len().min(MAX_LINE - 1);
        if found.len() == EXTRA_LINES + usize::from(ask.is_some_and(|ask| ask <= at)) {
            return (found, true);
        }
        let event = if long {
            Line::TooLong
        } else {
            Line::Reply(line.to_vec())
        };
        found.push(event);
        thrown += if long { line.len() } else { 0 };
        if thrown > MAX_THROWN {
            return (found, true);
        }
        start += part.len();
    }
    (found, false)
}

fn cut(output: &[u8], ask: Option<usize>, widths: &[usize]) -> (Vec<Line>, bool) {
    let mut found = Vec::new();
    let mut lines = Lines::default();
    let mut exceeded = false;
    let at = ask.unwrap_or(output.len());
    for (index, part) in [&output[..at], &output[at..]].into_iter().enumerate() {
        if index == 1 && ask.is_some() {
            lines.asked();
        }
        let mut left = part;
        for width in widths.iter().cycle() {
            if left.is_empty() {
                break;
            }
            let (chunk, rest) = left.split_at(left.len().min(*width));
            exceeded = lines.feed(chunk, |line| found.push(line));
            left = rest;
        }
    }
    lines.discard_partial();
    (found, exceeded)
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(40))]
    #[test]
    fn chunks_agree_with_whole_lines(
        mut output in prop::collection::vec(any::<u8>(), 0..200),
        lengths in prop::collection::vec(
            prop_oneof![0..4usize, MAX_LINE - 2..MAX_LINE + 3],
            0..8,
        ),
        flood in any::<bool>(),
        empty in 0..110usize,
        ask in prop::option::of(any::<usize>()),
        widths in prop::collection::vec(1..100_000usize, 1..10),
    ) {
        output.resize(output.len() + empty, b'\n');
        for length in lengths {
            output.resize(output.len() + length, 0xff);
            output.push(b'\n');
        }
        if flood {
            output.resize(output.len() + MAX_THROWN + 1, b'x');
        } else {
            output.pop();
        }
        let ask = ask.map(|at| at % (output.len() + 1));
        let whole = cut(&output, None, &[usize::MAX]);
        prop_assert_eq!(&cut(&output, None, &widths), &whole);
        prop_assert_eq!(reference(&output, None), whole);
        let between_requests = cut(&output, ask, &widths);
        prop_assert_eq!(&cut(&output, ask, &[usize::MAX]), &between_requests);
        prop_assert_eq!(reference(&output, ask), between_requests);
    }
}

#[test]
fn thrown_byte_limit() {
    let mut lines = Lines::default();
    let mut found = Vec::new();
    let mut long = vec![0; MAX_LINE];
    long.push(b'\n');
    for _ in 0..MAX_THROWN / MAX_LINE - 1 {
        assert!(!lines.feed(&long, |line| found.push(line)));
    }
    assert!(!lines.feed(&long[..MAX_LINE], |line| found.push(line)));
    assert_eq!(found, [const { Line::TooLong }; MAX_THROWN / MAX_LINE]);
    assert!(lines.feed(b"x\ny\n", |line| found.push(line)));
    assert_eq!(found.len(), MAX_THROWN / MAX_LINE);
}
