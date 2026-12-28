//! The ladder against `specs/ladder/vectors.json`, which every version must reproduce.

use serde_json::{Value, json};

use super::{
    Ending, Entry, GameResult, Line, Settings, Status, game_points, leaderboard, must_pause,
    next_game, ranks, round, seats,
};
use crate::seeds::Seed;

fn vectors(part: &str) -> Vec<Value> {
    let all: Value =
        serde_json::from_str(include_str!("../../../../specs/ladder/vectors.json")).unwrap();
    let vectors = all[part].as_array().unwrap().clone();
    assert_ne!(vectors.len(), 0);
    vectors
}

fn number(value: &Value) -> u64 {
    value.as_u64().unwrap()
}

fn count(value: &Value) -> usize {
    usize::try_from(number(value)).unwrap()
}

fn text(value: &Value) -> String {
    value.as_str().unwrap().to_owned()
}

fn list<T>(value: &Value, read: impl Fn(&Value) -> T) -> Vec<T> {
    value.as_array().unwrap().iter().map(read).collect()
}

fn ending(value: &Value) -> Ending {
    if value["ranks"].is_array() {
        return Ending::Completed(list(&value["ranks"], count));
    }
    if value["scores"].is_array() {
        let scores = list(&value["scores"], |score| score.as_f64().unwrap());
        let higher_wins = value["higher_score_wins"].as_bool().unwrap();
        return Ending::Completed(ranks(&scores, higher_wins).unwrap());
    }
    if value["did_not_start"].is_array() {
        return Ending::DidNotStart(list(&value["did_not_start"], count));
    }
    if value["game_error"].is_boolean() {
        return Ending::GameError;
    }
    assert!(value["host_fault"].as_bool().unwrap());
    Ending::HostFault
}

/// The results of one entry, in the order of play.
fn results(name: &Value, games: &Value) -> Vec<GameResult> {
    let mut results = Vec::new();
    for game in games.as_array().unwrap() {
        let players = game["players"].as_array().unwrap();
        let points = game_points(players.len(), &ending(game)).unwrap();
        for (player, points) in players.iter().zip(points) {
            if let (true, Some(points)) = (player[0] == *name, points) {
                results.push(GameResult {
                    block: number(&game["block"]),
                    version: player[1].to_string(),
                    points,
                });
            }
        }
    }
    results
}

fn entries(ladder: &Value) -> Vec<Entry> {
    list(&ladder["entries"], |entry| Entry {
        name: text(&entry["name"]),
        author: text(&entry["author"]),
        version: entry["version"].to_string(),
        status: if entry["gone"] == true {
            Status::Gone
        } else if entry["paused"] == true {
            Status::Paused
        } else {
            Status::Active
        },
        results: results(&entry["name"], &ladder["games"]),
    })
}

fn bits(number: f64) -> String {
    format!("{:016x}", number.to_bits())
}

fn line(line: &Line) -> Value {
    json!({
        "name": line.name,
        "rating": bits(line.rating.value),
        "low": bits(line.rating.low),
        "high": bits(line.rating.high),
        "place": line.place,
        "best": line.best,
        "worst": line.worst,
        "games": line.results,
        "current": line.current_results,
        "provisional": line.provisional,
    })
}

#[test]
fn the_leaderboards_match_the_vectors() {
    for ladder in vectors("ladders") {
        let settings = Settings {
            old_games: count(&ladder["rules"]["old_games"]),
            provisional: count(&ladder["rules"]["provisional"]),
            ..Settings::default()
        };
        let players = count(&ladder["players"]);
        let board = leaderboard(players, &settings, &entries(&ladder)).unwrap();
        let board: Vec<Value> = board.iter().map(line).collect();
        assert_eq!(json!(board), ladder["leaderboard"]);
    }
}

#[test]
fn the_tables_match_the_vectors() {
    for ladder in vectors("ladders") {
        let players = count(&ladder["players"]);
        let seed = Seed::from_bytes([u8::try_from(number(&ladder["seed_byte"])).unwrap(); 32]);
        let tables = round(players, number(&ladder["round"]), &seed, &entries(&ladder)).unwrap();
        assert_eq!(json!(tables), ladder["tables"]);
        let first = tables.first().map_or_else(Vec::new, |table| {
            (0..players).map(|game| seats(table, game)).collect()
        });
        assert_eq!(json!(first), ladder["seats_of_first_table"]);
    }
}

#[test]
fn the_games_of_a_block_match_the_vectors() {
    for block in vectors("blocks") {
        let endings = list(&block["endings"], ending);
        let next = |done| {
            let endings = endings.get(..done).unwrap();
            next_game(count(&block["players"]), count(&block["repeats"]), endings).unwrap()
        };
        let games: Vec<usize> = (0..endings.len()).filter_map(next).collect();
        assert_eq!(json!(games), block["games"]);
        assert_eq!(next(endings.len()), None);
    }
}

#[test]
fn the_pauses_match_the_vectors() {
    for pause in vectors("pauses") {
        let settings = Settings {
            failed_in_a_row: count(&pause["failed_in_a_row"]),
            failed: count(&pause["failed"]),
            failed_of: count(&pause["failed_of"]),
            ..Settings::default()
        };
        let failed: Vec<bool> = text(&pause["failed_starts"])
            .chars()
            .map(|mark| mark == '1')
            .collect();
        assert_eq!(must_pause(&settings, &failed), pause["pause"], "{pause}");
    }
}
