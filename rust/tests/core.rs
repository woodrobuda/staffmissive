// Copyright 2026 Roy Woods
use serde_json::json;
use staffmissive::clock;
use staffmissive::http::dispatch;
use staffmissive::App;

fn app() -> App {
    clock::set_frozen(Some(clock::frozen_fixture()));
    App::test().expect("app")
}

#[test]
fn health_and_ready() {
    let app = app();
    let (st, body) = dispatch(&app, "GET", "/health", None, None);
    assert_eq!(st, 200);
    assert_eq!(body["status"], "ok");
    let (st, body) = dispatch(&app, "GET", "/ready", None, None);
    assert_eq!(st, 200);
    assert_eq!(body["status"], "ready");
}

#[test]
fn assignment_submit_and_authz() {
    let app = app();
    let (st, assigned) = dispatch(
        &app,
        "POST",
        "/surveys/wellbeing-demo/assignments",
        Some("provider-1"),
        Some(json!({"patient_id": "patient-1", "idempotency_key": "assign-0001"})),
    );
    assert_eq!(st, 200, "{assigned}");
    let aid = assigned["id"].as_i64().unwrap();
    let (st, replay) = dispatch(
        &app,
        "POST",
        "/surveys/wellbeing-demo/assignments",
        Some("provider-1"),
        Some(json!({"patient_id": "patient-1", "idempotency_key": "assign-0001"})),
    );
    assert_eq!(st, 200);
    assert_eq!(replay["idempotent_replay"], true);
    let (st, submitted) = dispatch(
        &app,
        "POST",
        &format!("/assignments/{aid}/responses"),
        Some("patient-1"),
        Some(json!({"answers": {"q1": 2, "q2": 3}})),
    );
    assert_eq!(st, 200, "{submitted}");
    assert_eq!(submitted["score"], 5);
    let (st, denied) = dispatch(
        &app,
        "GET",
        &format!("/provider/assignments/{aid}/result"),
        Some("provider-2"),
        None,
    );
    assert_eq!(st, 404, "{denied}");
    let (st, result) = dispatch(
        &app,
        "GET",
        &format!("/provider/assignments/{aid}/result"),
        Some("provider-1"),
        None,
    );
    assert_eq!(st, 200, "{result}");
    assert_eq!(result["score"], 5);
}

#[test]
fn messaging_and_cross_provider_denial() {
    let app = app();
    let (st, thread) = dispatch(
        &app,
        "POST",
        "/messages/threads",
        Some("provider-1"),
        Some(json!({"patient_id": "patient-1", "subject": "Hi", "body": "Hello"})),
    );
    assert_eq!(st, 200, "{thread}");
    let tid = thread["id"].as_i64().unwrap();
    let (st, msgs) = dispatch(
        &app,
        "GET",
        &format!("/messages/threads/{tid}/messages"),
        Some("patient-1"),
        None,
    );
    assert_eq!(st, 200, "{msgs}");
    let (st, denied) = dispatch(
        &app,
        "GET",
        &format!("/messages/threads/{tid}/messages"),
        Some("provider-2"),
        None,
    );
    assert_eq!(st, 404, "{denied}");
}

#[test]
fn audit_chain_verifies() {
    let app = app();
    let _ = dispatch(&app, "GET", "/provider/patients", Some("provider-1"), None);
    let (st, body) = dispatch(&app, "GET", "/admin/audit/verify", Some("admin-1"), None);
    assert_eq!(st, 200, "{body}");
    assert_eq!(body["valid"], true);
}

#[test]
fn crypto_round_trip_and_fingerprint_stable() {
    let cipher = staffmissive::crypto::FieldCipher::new(
        &[staffmissive::config::fixed_fernet_key()],
        &"f".repeat(40),
    )
    .unwrap();
    let token = cipher.encrypt("synthetic body").unwrap();
    assert_eq!(cipher.decrypt(&token).unwrap(), "synthetic body");
    assert_eq!(cipher.fingerprint("abc"), cipher.fingerprint("abc"));
}

#[test]
fn surveys_have_keys_not_item_text() {
    assert_eq!(staffmissive::surveys::PHQ9.items.len(), 9);
    assert!(staffmissive::surveys::PHQ9
        .items
        .iter()
        .all(|k| k.starts_with('q')));
}
