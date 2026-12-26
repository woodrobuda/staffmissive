// Copyright 2026 Roy Woods
//! Synthetic demo data ONLY.
use crate::clock::{isoformat, utcnow};
use crate::error::ApiError;
use rusqlite::{params, Connection, OptionalExtension};

pub const DEMO_ISSUER: &str = "https://idp.example.test";

pub fn seed_demo(conn: &Connection) -> Result<bool, ApiError> {
    let exists: Option<String> = conn
        .query_row("SELECT id FROM people WHERE id = 'provider-1'", [], |row| {
            row.get(0)
        })
        .optional()?;
    if exists.is_some() {
        return Ok(false);
    }
    let people = [
        ("provider-1", "provider", "clinic-1", "sub-provider-1"),
        ("provider-2", "provider", "clinic-1", "sub-provider-2"),
        ("patient-1", "patient", "clinic-1", "sub-patient-1"),
        ("patient-2", "patient", "clinic-1", "sub-patient-2"),
        ("nurse-1", "nurse", "clinic-1", "sub-nurse-1"),
        ("frontdesk-1", "front_desk", "clinic-1", "sub-frontdesk-1"),
        ("admin-1", "admin", "clinic-1", "sub-admin-1"),
        ("provider-9", "provider", "clinic-2", "sub-provider-9"),
        ("patient-9", "patient", "clinic-2", "sub-patient-9"),
        ("admin-9", "admin", "clinic-2", "sub-admin-9"),
    ];
    for (id, role, org, sub) in people {
        conn.execute(
            "INSERT INTO people (id, role, organization_id, oidc_issuer, oidc_subject, is_active, care_status)
             VALUES (?1, ?2, ?3, ?4, ?5, 1, 'active')",
            params![id, role, org, DEMO_ISSUER, sub],
        )?;
    }
    conn.execute(
        "INSERT INTO instruments (id, title, current_version, active, scoring) VALUES ('wellbeing-demo', 'Fictional Wellbeing Check-in', 1, 1, NULL)",
        [],
    )?;
    let now = isoformat(utcnow());
    for (iid, title, scoring, n) in [("phq-9", "PHQ-9", "phq9", 9), ("gad-7", "GAD-7", "gad7", 7)] {
        conn.execute(
            "INSERT INTO instruments (id, title, current_version, active, scoring) VALUES (?1, ?2, 1, 1, ?3)",
            params![iid, title, scoring],
        )?;
        let mut questions = serde_json::Map::new();
        for i in 1..=n {
            questions.insert(format!("q{i}"), serde_json::json!({"min": 0, "max": 3}));
        }
        conn.execute(
            "INSERT INTO instrument_versions (instrument_id, version, questions_json, created_at) VALUES (?1, 1, ?2, ?3)",
            params![iid, serde_json::Value::Object(questions).to_string(), now],
        )?;
    }
    conn.execute(
        "INSERT INTO instrument_versions (instrument_id, version, questions_json, created_at) VALUES ('wellbeing-demo', 1, ?1, ?2)",
        params![r#"{"q1":{"min":0,"max":4},"q2":{"min":0,"max":4}}"#, now],
    )?;
    for (org, provider, patient) in [
        ("clinic-1", "provider-1", "patient-1"),
        ("clinic-1", "provider-2", "patient-2"),
        ("clinic-2", "provider-9", "patient-9"),
    ] {
        conn.execute(
            "INSERT INTO care_relationships (organization_id, provider_id, patient_id, active, created_at) VALUES (?1, ?2, ?3, 1, ?4)",
            params![org, provider, patient, now],
        )?;
    }
    Ok(true)
}
