// Copyright 2026 Roy Woods
use crate::clock::{isoformat, utcnow};
use crate::crypto::{canonical_json, sha256_hex};
use crate::error::ApiError;
use rusqlite::{params, Connection, OptionalExtension};
use serde_json::json;

pub const GENESIS: &str = "0000000000000000000000000000000000000000000000000000000000000000";

fn digest(
    prev: &str,
    org: &str,
    actor: &str,
    action: &str,
    rtype: &str,
    rid: &str,
    outcome: &str,
    at: &str,
) -> String {
    let payload = json!({
        "prev": prev,
        "org": org,
        "actor": actor,
        "action": action,
        "type": rtype,
        "rid": rid,
        "outcome": outcome,
        "at": at,
    });
    sha256_hex(canonical_json(&payload).as_bytes())
}

pub fn record(
    conn: &Connection,
    org: &str,
    actor: &str,
    action: &str,
    rtype: &str,
    rid: impl ToString,
    outcome: &str,
) -> Result<(), ApiError> {
    let last: Option<String> = conn
        .query_row(
            "SELECT hash FROM audit_events ORDER BY id DESC LIMIT 1",
            [],
            |row| row.get(0),
        )
        .optional()?;
    let prev = last.unwrap_or_else(|| GENESIS.to_string());
    let at = isoformat(utcnow());
    let rid = rid.to_string();
    let rid = if rid.len() > 120 {
        rid[..120].to_string()
    } else {
        rid
    };
    let hash = digest(&prev, org, actor, action, rtype, &rid, outcome, &at);
    conn.execute(
        "INSERT INTO audit_events (organization_id, actor_id, action, resource_type, resource_id, outcome, created_at, prev_hash, hash)
         VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9)",
        params![org, actor, action, rtype, rid, outcome, at, prev, hash],
    )?;
    Ok(())
}

pub fn record_denied(
    conn: &Connection,
    org: &str,
    actor: &str,
    action: &str,
    rtype: &str,
    rid: impl ToString,
) -> Result<(), ApiError> {
    record(conn, org, actor, action, rtype, rid, "denied")
}

pub struct ChainStatus {
    pub valid: bool,
    pub checked: i64,
    pub first_bad_id: Option<i64>,
}

pub fn verify_chain(conn: &Connection) -> Result<ChainStatus, ApiError> {
    let mut stmt = conn.prepare(
        "SELECT id, organization_id, actor_id, action, resource_type, resource_id, outcome, created_at, prev_hash, hash
         FROM audit_events ORDER BY id",
    )?;
    let mut prev = GENESIS.to_string();
    let mut checked = 0i64;
    let rows = stmt.query_map([], |row| {
        Ok((
            row.get::<_, i64>(0)?,
            row.get::<_, String>(1)?,
            row.get::<_, String>(2)?,
            row.get::<_, String>(3)?,
            row.get::<_, String>(4)?,
            row.get::<_, String>(5)?,
            row.get::<_, String>(6)?,
            row.get::<_, String>(7)?,
            row.get::<_, String>(8)?,
            row.get::<_, String>(9)?,
        ))
    })?;
    for row in rows {
        let (id, org, actor, action, rtype, rid, outcome, at, prev_hash, hash) = row?;
        let expect = digest(&prev, &org, &actor, &action, &rtype, &rid, &outcome, &at);
        if prev_hash != prev || hash != expect {
            return Ok(ChainStatus {
                valid: false,
                checked,
                first_bad_id: Some(id),
            });
        }
        prev = hash;
        checked += 1;
    }
    Ok(ChainStatus {
        valid: true,
        checked,
        first_bad_id: None,
    })
}
