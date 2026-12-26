// Copyright 2026 Roy Woods
use crate::audit;
use crate::clock::{isoformat, utcnow};
use crate::error::ApiError;
use crate::orgconfig::OrgSettings;
use rusqlite::{params, Connection, OptionalExtension};
use serde_json::{json, Value};

pub const CARE_TEAM_CHANGE_NOTICE: &str = "Your care team has changed. Your messages and records are still here, and a member of your care team will continue to help you.";

pub fn notice_text(kind: &str) -> Option<&'static str> {
    match kind {
        "care_team_change" => Some(CARE_TEAM_CHANGE_NOTICE),
        _ => None,
    }
}

pub fn raise_alert(
    conn: &Connection,
    org: &str,
    kind: &str,
    recipient_id: &str,
    ref_: &str,
    patient_id: Option<&str>,
    priority: &str,
    detail: &Value,
    actor: &str,
) -> Result<Option<i64>, ApiError> {
    let exists: Option<i64> = conn
        .query_row(
            "SELECT id FROM care_alerts WHERE kind = ?1 AND ref = ?2 AND recipient_id = ?3",
            params![kind, ref_, recipient_id],
            |r| r.get(0),
        )
        .optional()?;
    if exists.is_some() {
        return Ok(None);
    }
    let now = isoformat(utcnow());
    let clipped = if ref_.len() > 120 { &ref_[..120] } else { ref_ };
    conn.execute(
        "INSERT INTO care_alerts (organization_id, kind, priority, patient_id, recipient_id, ref, detail_json, created_at)
         VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8)",
        params![
            org,
            kind,
            priority,
            patient_id,
            recipient_id,
            clipped,
            crate::crypto::canonical_json(detail),
            now
        ],
    )?;
    let id = conn.last_insert_rowid();
    audit::record(
        conn,
        org,
        actor,
        &format!("alert.{kind}"),
        "care_alert",
        id,
        "success",
    )?;
    Ok(Some(id))
}

fn active_staff(
    conn: &Connection,
    org: &str,
    pid: Option<&str>,
) -> Result<Option<String>, ApiError> {
    let Some(pid) = pid else {
        return Ok(None);
    };
    let row: Option<(String, String, i64, String)> = conn
        .query_row(
            "SELECT id, role, is_active, organization_id FROM people WHERE id = ?1",
            params![pid],
            |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?)),
        )
        .optional()?;
    Ok(match row {
        Some((id, role, active, organization_id))
            if active == 1 && organization_id == org && role != "patient" =>
        {
            Some(id)
        }
        _ => None,
    })
}

pub fn self_harm_alert(
    conn: &Connection,
    org: &str,
    assignment_id: i64,
    instrument_id: &str,
    provider_id: &str,
    patient_id: &str,
    actor: &str,
    settings: &OrgSettings,
) -> Result<(), ApiError> {
    let contact = active_staff(conn, org, settings.safety_contact_id.as_deref())?;
    let recipient = contact.unwrap_or_else(|| provider_id.to_string());
    raise_alert(
        conn,
        org,
        "self_harm_item",
        &recipient,
        &format!("assignment:{assignment_id}"),
        Some(patient_id),
        "urgent",
        &json!({"assignment_id": assignment_id, "instrument_id": instrument_id}),
        actor,
    )?;
    Ok(())
}

pub fn patient_status(conn: &Connection, patient_id: &str) -> Result<String, ApiError> {
    let status: Option<String> = conn
        .query_row(
            "SELECT care_status FROM people WHERE id = ?1",
            params![patient_id],
            |r| r.get(0),
        )
        .optional()?;
    Ok(status.unwrap_or_else(|| "unknown".into()))
}

pub fn ensure_outbound_allowed(
    conn: &Connection,
    org: &str,
    actor: &str,
    patient_id: &str,
    rtype: &str,
    rid: impl ToString,
) -> Result<(), ApiError> {
    let status = patient_status(conn, patient_id)?;
    if status != "active" {
        audit::record_denied(conn, org, actor, "message.outbound_blocked", rtype, rid)?;
        return Err(ApiError::conflict(format!(
            "Patient is {status}; outbound messages are blocked. Records are kept."
        )));
    }
    Ok(())
}
