// Copyright 2026 Roy Woods
use staffmissive::ai::{ai_enabled_from, contains_dosing, mock_complete, redact};
use staffmissive::clock;
use staffmissive::http::dispatch;
use staffmissive::App;
use std::sync::Mutex;

static ENV_LOCK: Mutex<()> = Mutex::new(());

#[test]
fn kill_switch_disabled_by_default_and_override_wins() {
    assert!(!ai_enabled_from(None, None));
    assert!(!ai_enabled_from(None, Some("0")));
    assert!(ai_enabled_from(None, Some("1")));
    assert!(!ai_enabled_from(Some("1"), Some("1")));
    assert!(!ai_enabled_from(Some("true"), Some("1")));
}

#[test]
fn redaction_masks_identifiers() {
    let text = redact("Contact 555-123-4567 or pat@example.test SSN 123-45-6789");
    assert!(text.contains("[PHONE]"));
    assert!(text.contains("[EMAIL]"));
    assert!(text.contains("[SSN]"));
    assert!(!text.contains("pat@example.test"));
}

#[test]
fn mock_never_sends_and_draft_is_advisory() {
    let reply = mock_complete("reply", &[("patient".into(), "hello".into())]);
    assert!(reply.contains("follow up"));
    let summary = mock_complete("summary", &[("patient".into(), "hello".into())]);
    assert!(summary.contains("What happened"));
    assert!(!contains_dosing(&reply));
}

#[test]
fn ai_status_off_by_default() {
    let _guard = ENV_LOCK.lock().unwrap();
    clock::set_frozen(Some(clock::frozen_fixture()));
    std::env::remove_var("REPO_AI_ENABLED");
    std::env::set_var("REPO_AI_DISABLED", "1");
    let app = App::test().unwrap();
    let (st, body) = dispatch(&app, "GET", "/staff/ai/status", Some("provider-1"), None);
    assert_eq!(st, 200, "{body}");
    assert_eq!(body["ai_features"], "disabled");
    std::env::remove_var("REPO_AI_DISABLED");
}

#[test]
fn patient_cannot_read_ai_status() {
    let app = App::test().unwrap();
    let (st, _) = dispatch(&app, "GET", "/staff/ai/status", Some("patient-1"), None);
    assert_eq!(st, 403);
}

#[cfg(feature = "ai")]
#[test]
fn enabled_mock_tools_are_read_only() {
    let _guard = ENV_LOCK.lock().unwrap();
    std::env::set_var("REPO_AI_ENABLED", "1");
    std::env::remove_var("REPO_AI_DISABLED");
    std::env::set_var("STAFFMISSIVE_TEST_OFFLINE", "1");
    clock::set_frozen(Some(clock::frozen_fixture()));
    let app = App::test().unwrap();
    let conn_count = {
        let conn = app.conn.lock().unwrap();
        conn.query_row("SELECT COUNT(*) FROM messages", [], |r| r.get::<_, i64>(0))
            .unwrap()
    };
    let p = staffmissive::auth::Principal {
        id: "provider-1".into(),
        role: "provider".into(),
        organization_id: "clinic-1".into(),
        delegated: false,
    };
    let overview = staffmissive::ai::runtime::org_overview(&app, &p).unwrap();
    assert_eq!(overview["organization_id"], "clinic-1");
    let status = staffmissive::ai::runtime::survey_status(&app, &p).unwrap();
    assert_eq!(status["answers_included"], false);
    assert_eq!(status["instrument_text_included"], false);
    let after = {
        let conn = app.conn.lock().unwrap();
        conn.query_row("SELECT COUNT(*) FROM messages", [], |r| r.get::<_, i64>(0))
            .unwrap()
    };
    assert_eq!(conn_count, after);
    std::env::remove_var("REPO_AI_ENABLED");
}
