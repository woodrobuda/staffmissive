// Copyright 2026 Roy Woods
//! Read-only AI tools and optional OpenAI-compatible client. Tests use the mock and never open sockets.
use super::{ai_enabled, mock_complete, redact};
use crate::app::App;
use crate::auth::Principal;
use crate::error::ApiError;
use rusqlite::params;
use serde_json::{json, Value};

pub fn require_enabled() -> Result<(), ApiError> {
    if ai_enabled() {
        Ok(())
    } else {
        Err(ApiError::http(503, super::disabled_message()))
    }
}

pub fn org_overview(app: &App, p: &Principal) -> Result<Value, ApiError> {
    require_enabled()?;
    if p.role == "patient" {
        return Err(ApiError::forbidden("staff only"));
    }
    let conn = app
        .conn
        .lock()
        .map_err(|_| ApiError::Internal("lock".into()))?;
    let patients: i64 = conn.query_row(
        "SELECT COUNT(*) FROM people WHERE organization_id = ?1 AND role = 'patient'",
        params![p.organization_id],
        |r| r.get(0),
    )?;
    let rels: i64 = conn.query_row(
        "SELECT COUNT(*) FROM care_relationships WHERE organization_id = ?1 AND active = 1",
        params![p.organization_id],
        |r| r.get(0),
    )?;
    let assigned: i64 = conn.query_row(
        "SELECT COUNT(*) FROM assignments WHERE organization_id = ?1 AND status = 'assigned'",
        params![p.organization_id],
        |r| r.get(0),
    )?;
    Ok(json!({
        "organization_id": p.organization_id,
        "patients": patients,
        "active_care_relationships": rels,
        "open_assignments": assigned
    }))
}

pub fn unanswered_overdue(app: &App, p: &Principal) -> Result<Value, ApiError> {
    require_enabled()?;
    if p.role == "patient" {
        return Err(ApiError::forbidden("staff only"));
    }
    let conn = app
        .conn
        .lock()
        .map_err(|_| ApiError::Internal("lock".into()))?;
    let mut stmt = conn.prepare(
        "SELECT t.id, t.patient_id,
                (SELECT sender_id FROM messages m WHERE m.thread_id = t.id ORDER BY m.id DESC LIMIT 1) AS last_sender
         FROM message_threads t
         WHERE t.organization_id = ?1 AND t.provider_id = ?2",
    )?;
    let rows = stmt.query_map(params![p.organization_id, p.id], |r| {
        Ok((
            r.get::<_, i64>(0)?,
            r.get::<_, String>(1)?,
            r.get::<_, Option<String>>(2)?,
        ))
    })?;
    let mut unanswered = Vec::new();
    for row in rows {
        let (id, patient, last) = row?;
        if last.as_deref() == Some(patient.as_str()) {
            unanswered.push(json!({"thread_id": id, "patient_id": patient, "waiting_on": "staff"}));
        }
    }
    let overdue: i64 = conn.query_row(
        "SELECT COUNT(*) FROM assignments WHERE organization_id = ?1 AND provider_id = ?2 AND status = 'assigned' AND due_at IS NOT NULL AND due_at < ?3",
        params![p.organization_id, p.id, crate::clock::isoformat(crate::clock::utcnow())],
        |r| r.get(0),
    )?;
    Ok(json!({"unanswered_threads": unanswered, "overdue_assignments": overdue}))
}

pub fn survey_status(app: &App, p: &Principal) -> Result<Value, ApiError> {
    require_enabled()?;
    let conn = app
        .conn
        .lock()
        .map_err(|_| ApiError::Internal("lock".into()))?;
    let mut stmt = conn.prepare(
        "SELECT status, COUNT(*) FROM assignments WHERE organization_id = ?1 GROUP BY status",
    )?;
    let rows = stmt.query_map(params![p.organization_id], |r| {
        Ok((r.get::<_, String>(0)?, r.get::<_, i64>(1)?))
    })?;
    let mut counts = serde_json::Map::new();
    for row in rows {
        let (status, n) = row?;
        counts.insert(status, json!(n));
    }
    Ok(
        json!({"assignments_by_status": counts, "answers_included": false, "instrument_text_included": false}),
    )
}

pub fn thread_summary(app: &App, p: &Principal, thread_id: i64) -> Result<Value, ApiError> {
    require_enabled()?;
    let messages = app.list_messages(p, thread_id)?;
    let mut transcript = Vec::new();
    if let Some(arr) = messages.as_array() {
        for m in arr {
            let body = m.get("body").and_then(Value::as_str).unwrap_or("");
            let sender = m.get("sender_id").and_then(Value::as_str).unwrap_or("");
            transcript.push((sender.to_string(), redact(body)));
        }
    }
    let summary = mock_complete("summary", &transcript);
    Ok(json!({
        "thread_id": thread_id,
        "summary": summary,
        "label": super::SUMMARY_LABEL,
        "ai_generated": true,
        "patient_visible": false,
        "what_happened": format!("{} authorized messages", transcript.len()),
        "what_is_open": "staff review",
        "who_is_waiting": "see unanswered overview"
    }))
}

pub fn draft_reply(app: &App, p: &Principal, thread_id: i64) -> Result<Value, ApiError> {
    require_enabled()?;
    let messages = app.list_messages(p, thread_id)?;
    let mut transcript = Vec::new();
    if let Some(arr) = messages.as_array() {
        for m in arr {
            let body = m.get("body").and_then(Value::as_str).unwrap_or("");
            transcript.push(("msg".into(), redact(body)));
        }
    }
    let suggestion = mock_complete("reply", &transcript);
    if super::contains_dosing(&suggestion) {
        return Ok(json!({
            "thread_id": thread_id,
            "suggestion": null,
            "withheld_reason": "possible_dosing_instructions",
            "status": "draft",
            "sent": false,
            "label": super::AI_LABEL
        }));
    }
    Ok(json!({
        "thread_id": thread_id,
        "suggestion": suggestion,
        "status": "draft",
        "sent": false,
        "ai_generated": true,
        "label": super::AI_LABEL,
        "next_step": "Staff edits and sends; AI never sends."
    }))
}

pub fn complete_openai(base_url: &str, model: &str, prompt: &str) -> Result<String, ApiError> {
    require_enabled()?;
    if std::env::var("STAFFMISSIVE_AI_PROVIDER").unwrap_or_default() == "fake"
        || std::env::var("STAFFMISSIVE_TEST_OFFLINE").ok().as_deref() == Some("1")
    {
        return Ok(mock_complete("reply", &[("staff".into(), prompt.into())]));
    }
    #[cfg(feature = "ai")]
    {
        let client = reqwest::blocking::Client::builder()
            .redirect(reqwest::redirect::Policy::none())
            .build()
            .map_err(|e| ApiError::Internal(e.to_string()))?;
        let url = format!("{}/chat/completions", base_url.trim_end_matches('/'));
        let resp = client
            .post(url)
            .json(&json!({
                "model": model,
                "messages": [{"role": "user", "content": prompt}]
            }))
            .send()
            .map_err(|_| ApiError::http(502, "AI model endpoint unavailable"))?;
        let data: Value = resp
            .json()
            .map_err(|_| ApiError::http(502, "AI model endpoint unavailable"))?;
        Ok(data["choices"][0]["message"]["content"]
            .as_str()
            .unwrap_or("")
            .to_string())
    }
    #[cfg(not(feature = "ai"))]
    {
        let _ = (base_url, model, prompt);
        Err(ApiError::http(503, super::disabled_message()))
    }
}
