// Copyright 2026 Roy Woods
//! Golden parity checker. `--check` must report 0 gap / 0 fail.
use serde_json::Value;
use staffmissive::clock;
use staffmissive::http::dispatch;
use staffmissive::App;
use std::fs;
use std::path::PathBuf;

fn fixtures_dir() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("fixtures")
}

fn normalize(value: &Value) -> Value {
    match value {
        Value::Object(map) => {
            let mut out = serde_json::Map::new();
            for (k, v) in map {
                if matches!(
                    k.as_str(),
                    "created_at"
                        | "submitted_at"
                        | "accepted_at"
                        | "due_at"
                        | "acknowledged_at"
                        | "ended_at"
                        | "answers_fingerprint"
                ) {
                    if v.is_null() {
                        out.insert(k.clone(), Value::Null);
                    } else {
                        out.insert(k.clone(), Value::String("<normalized>".into()));
                    }
                } else {
                    out.insert(k.clone(), normalize(v));
                }
            }
            Value::Object(out)
        }
        Value::Array(items) => Value::Array(items.iter().map(normalize).collect()),
        other => other.clone(),
    }
}

fn main() {
    let check = std::env::args().any(|a| a == "--check");
    clock::set_frozen(Some(clock::frozen_fixture()));
    let golden_path = fixtures_dir().join("golden").join("core.json");
    let golden: Value =
        serde_json::from_str(&fs::read_to_string(&golden_path).expect("golden")).expect("json");
    let app = App::test().expect("app");
    let mut gaps = 0usize;
    let mut fails = 0usize;
    let scenarios = golden.as_array().cloned().unwrap_or_default();
    for step in &scenarios {
        let method = step["method"].as_str().unwrap_or("GET");
        let path = step["path"].as_str().unwrap_or("/");
        let user = step.get("user").and_then(Value::as_str);
        let body = step.get("body").cloned();
        let (status, got) = dispatch(&app, method, path, user, body);
        let expect_status = step["status"].as_u64().unwrap_or(0) as u16;
        let expect_body = normalize(&step["body_out"]);
        let got_body = normalize(&got);
        if status != expect_status || got_body != expect_body {
            fails += 1;
            eprintln!("FAIL {method} {path} status {status} expected {expect_status}");
            eprintln!("  expected {}", expect_body);
            eprintln!("  got      {}", got_body);
        }
    }
    if scenarios.is_empty() {
        gaps += 1;
    }
    println!(
        "parity: {} gap / {} fail ({} scenarios)",
        gaps,
        fails,
        scenarios.len()
    );
    if check && (gaps > 0 || fails > 0) {
        std::process::exit(1);
    }
}
