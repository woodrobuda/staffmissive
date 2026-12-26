// Copyright 2026 Roy Woods
use crate::app::App;
use crate::audit;
use crate::auth::{self, Principal};
use crate::clock::{isoformat, utcnow};
use crate::crypto::canonical_json;
use crate::error::ApiError;
use crate::orgconfig::{self, EMERGENCY_NOTICE};
use crate::policy::CLINICAL_ROLES;
use crate::presend;
use crate::safety;
use crate::sanitize::{clean_text, escape_for_output};
use crate::surveys;
use rusqlite::{params, OptionalExtension};
use serde_json::{json, Value};

impl App {
    fn authorized_thread(
        &self,
        conn: &rusqlite::Connection,
        p: &Principal,
        thread_id: i64,
    ) -> Result<(i64, String, String, String), ApiError> {
        let settings = self.effective(conn, &p.organization_id)?;
        let staff_ok = CLINICAL_ROLES.contains(&p.role.as_str())
            && crate::policy::has_cap(&p.role, &settings, "messages.read");
        let row = conn
            .query_row(
                "SELECT id, organization_id, provider_id, patient_id, subject_ciphertext FROM message_threads WHERE id = ?1",
                params![thread_id],
                |r| {
                    Ok((
                        r.get::<_, i64>(0)?,
                        r.get::<_, String>(1)?,
                        r.get::<_, String>(2)?,
                        r.get::<_, String>(3)?,
                    ))
                },
            )
            .optional()?;
        let ok = match &row {
            Some((_, org, provider, patient)) => {
                (staff_ok || p.role == "patient")
                    && org == &p.organization_id
                    && ((staff_ok && provider == &p.id)
                        || (p.role == "patient" && patient == &p.id))
                    && auth::active_relationship(conn, org, provider, patient)?
            }
            None => false,
        };
        if !ok {
            audit::record_denied(
                conn,
                &p.organization_id,
                &p.id,
                "thread.access",
                "thread",
                thread_id,
            )?;
            return Err(ApiError::not_found("Thread not found"));
        }
        Ok(row.unwrap())
    }

    pub fn create_thread(&self, p: &Principal, payload: &Value) -> Result<Value, ApiError> {
        auth::reject_delegated(p)?;
        let conn = self
            .conn
            .lock()
            .map_err(|_| ApiError::Internal("lock".into()))?;
        self.require_cap_public(&conn, p, "threads.create")?;
        let patient_id = payload
            .get("patient_id")
            .and_then(Value::as_str)
            .unwrap_or("");
        let subject = clean_text(payload.get("subject").and_then(Value::as_str).unwrap_or(""));
        let body = clean_text(payload.get("body").and_then(Value::as_str).unwrap_or(""));
        let patient = auth::org_person(&conn, &p.organization_id, patient_id, &["patient"])?;
        if patient.is_none()
            || !auth::active_relationship(&conn, &p.organization_id, &p.id, patient_id)?
        {
            audit::record_denied(
                &conn,
                &p.organization_id,
                &p.id,
                "thread.create",
                "patient",
                patient_id,
            )?;
            return Err(ApiError::not_found("Patient not found"));
        }
        safety::ensure_outbound_allowed(
            &conn,
            &p.organization_id,
            &p.id,
            patient_id,
            "patient",
            patient_id,
        )?;
        if subject.is_empty() || body.is_empty() {
            return Err(ApiError::unprocessable("Subject and body cannot be blank"));
        }
        let now = isoformat(utcnow());
        conn.execute(
            "INSERT INTO message_threads (organization_id, provider_id, patient_id, subject_ciphertext, created_at) VALUES (?1, ?2, ?3, ?4, ?5)",
            params![p.organization_id, p.id, patient_id, self.cipher.encrypt(&subject)?, now],
        )?;
        let tid = conn.last_insert_rowid();
        conn.execute(
            "INSERT INTO messages (thread_id, sender_id, body_ciphertext, sensitive, created_at) VALUES (?1, ?2, ?3, 0, ?4)",
            params![tid, p.id, self.cipher.encrypt(&body)?, now],
        )?;
        audit::record(
            &conn,
            &p.organization_id,
            &p.id,
            "thread.create",
            "thread",
            tid,
            "success",
        )?;
        Ok(json!({
            "id": tid,
            "subject": escape_for_output(&subject),
            "patient_id": patient_id,
            "provider_id": p.id,
            "created_at": now,
            "emergency_notice": EMERGENCY_NOTICE
        }))
    }

    pub(crate) fn require_cap_public(
        &self,
        conn: &rusqlite::Connection,
        p: &Principal,
        cap: &str,
    ) -> Result<crate::orgconfig::OrgSettings, ApiError> {
        let settings = self.effective(conn, &p.organization_id)?;
        if crate::policy::has_cap(&p.role, &settings, cap) {
            Ok(settings)
        } else {
            Err(ApiError::forbidden("Insufficient role"))
        }
    }

    pub fn list_threads(&self, p: &Principal) -> Result<Value, ApiError> {
        let conn = self
            .conn
            .lock()
            .map_err(|_| ApiError::Internal("lock".into()))?;
        if p.role != "patient" {
            self.require_cap_public(&conn, p, "messages.read")?;
        }
        let col = if p.role == "patient" {
            "patient_id"
        } else {
            "provider_id"
        };
        let sql = format!(
            "SELECT t.id, t.subject_ciphertext, t.patient_id, t.provider_id, t.created_at
             FROM message_threads t
             JOIN care_relationships r ON r.provider_id = t.provider_id AND r.patient_id = t.patient_id
               AND r.organization_id = t.organization_id AND r.active = 1
             WHERE t.{col} = ?1 AND t.organization_id = ?2 ORDER BY t.id"
        );
        let mut stmt = conn.prepare(&sql)?;
        let rows = stmt.query_map(params![p.id, p.organization_id], |r| {
            Ok((
                r.get::<_, i64>(0)?,
                r.get::<_, Vec<u8>>(1)?,
                r.get::<_, String>(2)?,
                r.get::<_, String>(3)?,
                r.get::<_, String>(4)?,
            ))
        })?;
        let mut out = Vec::new();
        for row in rows {
            let (id, ct, patient, provider, created) = row?;
            out.push(json!({
                "id": id,
                "subject": escape_for_output(&self.cipher.decrypt(&ct)?),
                "patient_id": patient,
                "provider_id": provider,
                "created_at": created,
                "emergency_notice": EMERGENCY_NOTICE
            }));
        }
        audit::record(
            &conn,
            &p.organization_id,
            &p.id,
            "threads.list",
            "person",
            &p.id,
            "success",
        )?;
        Ok(Value::Array(out))
    }

    pub fn list_messages(&self, p: &Principal, thread_id: i64) -> Result<Value, ApiError> {
        let conn = self
            .conn
            .lock()
            .map_err(|_| ApiError::Internal("lock".into()))?;
        let (tid, _, _, _) = self.authorized_thread(&conn, p, thread_id)?;
        let mut stmt = conn.prepare("SELECT id, sender_id, body_ciphertext, created_at FROM messages WHERE thread_id = ?1 ORDER BY id")?;
        let rows = stmt.query_map(params![tid], |r| {
            Ok((
                r.get::<_, i64>(0)?,
                r.get::<_, String>(1)?,
                r.get::<_, Option<Vec<u8>>>(2)?,
                r.get::<_, String>(3)?,
            ))
        })?;
        let mut out = Vec::new();
        for row in rows {
            let (id, sender, ct, created) = row?;
            let body = match ct {
                Some(bytes) => Some(escape_for_output(&self.cipher.decrypt(&bytes)?)),
                None => None,
            };
            out.push(json!({"id": id, "sender_id": sender, "body": body, "created_at": created}));
        }
        audit::record(
            &conn,
            &p.organization_id,
            &p.id,
            "thread.read",
            "thread",
            tid,
            "success",
        )?;
        Ok(Value::Array(out))
    }

    pub fn reply(&self, p: &Principal, thread_id: i64, payload: &Value) -> Result<Value, ApiError> {
        auth::reject_delegated(p)?;
        let conn = self
            .conn
            .lock()
            .map_err(|_| ApiError::Internal("lock".into()))?;
        let (tid, _, _, patient) = self.authorized_thread(&conn, p, thread_id)?;
        if p.role != "patient" {
            self.require_cap_public(&conn, p, "messages.send")?;
            safety::ensure_outbound_allowed(
                &conn,
                &p.organization_id,
                &p.id,
                &patient,
                "thread",
                tid,
            )?;
        }
        let body = clean_text(payload.get("body").and_then(Value::as_str).unwrap_or(""));
        if body.is_empty() {
            return Err(ApiError::unprocessable("Message cannot be blank"));
        }
        let sensitive = payload
            .get("sensitive")
            .and_then(Value::as_bool)
            .unwrap_or(false);
        let now = isoformat(utcnow());
        conn.execute(
            "INSERT INTO messages (thread_id, sender_id, body_ciphertext, sensitive, created_at) VALUES (?1, ?2, ?3, ?4, ?5)",
            params![tid, p.id, self.cipher.encrypt(&body)?, if sensitive { 1 } else { 0 }, now],
        )?;
        let mid = conn.last_insert_rowid();
        audit::record(
            &conn,
            &p.organization_id,
            &p.id,
            "message.reply",
            "thread",
            tid,
            "success",
        )?;
        let mut out = json!({"id": mid, "thread_id": tid, "emergency_notice": EMERGENCY_NOTICE});
        if p.role != "patient" {
            out["warnings"] = json!(presend::warnings(
                &conn,
                &p.organization_id,
                &patient,
                &body,
                sensitive
            ));
        }
        Ok(out)
    }

    pub fn create_relationship(&self, p: &Principal, payload: &Value) -> Result<Value, ApiError> {
        let conn = self
            .conn
            .lock()
            .map_err(|_| ApiError::Internal("lock".into()))?;
        self.require_cap_public(&conn, p, "care.manage")?;
        let provider_id = payload
            .get("provider_id")
            .and_then(Value::as_str)
            .unwrap_or("");
        let patient_id = payload
            .get("patient_id")
            .and_then(Value::as_str)
            .unwrap_or("");
        let prov = auth::org_person(&conn, &p.organization_id, provider_id, CLINICAL_ROLES)?;
        let pat = auth::org_person(&conn, &p.organization_id, patient_id, &["patient"])?;
        if prov.is_none() || pat.is_none() {
            audit::record_denied(
                &conn,
                &p.organization_id,
                &p.id,
                "care.create",
                "care_relationship",
                format!("{provider_id}:{patient_id}"),
            )?;
            return Err(ApiError::not_found("Provider or patient not found"));
        }
        let existing: Option<(i64, i64)> = conn
            .query_row(
                "SELECT id, active FROM care_relationships WHERE provider_id = ?1 AND patient_id = ?2",
                params![provider_id, patient_id],
                |r| Ok((r.get(0)?, r.get(1)?)),
            )
            .optional()?;
        let id = if let Some((id, active)) = existing {
            if active == 1 {
                return Err(ApiError::conflict("Relationship already active"));
            }
            conn.execute(
                "UPDATE care_relationships SET active = 1, ended_at = NULL WHERE id = ?1",
                params![id],
            )?;
            id
        } else {
            let now = isoformat(utcnow());
            conn.execute(
                "INSERT INTO care_relationships (organization_id, provider_id, patient_id, active, created_at) VALUES (?1, ?2, ?3, 1, ?4)",
                params![p.organization_id, provider_id, patient_id, now],
            )?;
            conn.last_insert_rowid()
        };
        audit::record(
            &conn,
            &p.organization_id,
            &p.id,
            "care.create",
            "care_relationship",
            id,
            "success",
        )?;
        Ok(json!({"id": id, "active": true}))
    }

    pub fn end_relationship(&self, p: &Principal, rel_id: i64) -> Result<Value, ApiError> {
        let conn = self
            .conn
            .lock()
            .map_err(|_| ApiError::Internal("lock".into()))?;
        self.require_cap_public(&conn, p, "care.manage")?;
        let row: Option<(String, i64)> = conn
            .query_row(
                "SELECT organization_id, active FROM care_relationships WHERE id = ?1",
                params![rel_id],
                |r| Ok((r.get(0)?, r.get(1)?)),
            )
            .optional()?;
        match row {
            Some((org, active)) if org == p.organization_id => {
                if active != 1 {
                    return Err(ApiError::conflict("Relationship already ended"));
                }
                conn.execute(
                    "UPDATE care_relationships SET active = 0, ended_at = ?1 WHERE id = ?2",
                    params![isoformat(utcnow()), rel_id],
                )?;
                audit::record(
                    &conn,
                    &p.organization_id,
                    &p.id,
                    "care.end",
                    "care_relationship",
                    rel_id,
                    "success",
                )?;
                Ok(json!({"id": rel_id, "active": false}))
            }
            _ => Err(ApiError::not_found("Relationship not found")),
        }
    }

    pub fn add_instrument_version(
        &self,
        p: &Principal,
        instrument_id: &str,
        payload: &Value,
    ) -> Result<Value, ApiError> {
        let conn = self
            .conn
            .lock()
            .map_err(|_| ApiError::Internal("lock".into()))?;
        self.require_cap_public(&conn, p, "instruments.manage")?;
        let title = payload.get("title").and_then(Value::as_str).unwrap_or("");
        let questions = payload.get("questions").cloned().unwrap_or(json!({}));
        let scoring = payload.get("scoring").and_then(Value::as_str);
        if let Some(obj) = questions.as_object() {
            for (k, spec) in obj {
                let min = spec.get("min").and_then(Value::as_i64).unwrap_or(0);
                let max = spec.get("max").and_then(Value::as_i64).unwrap_or(0);
                if min > max {
                    return Err(ApiError::unprocessable(format!("min > max for {k}")));
                }
            }
            if let Some(scoring) = scoring {
                let profile = surveys::profile(Some(scoring))
                    .ok_or_else(|| ApiError::unprocessable("unknown scoring"))?;
                let keys: Vec<String> = obj.keys().cloned().collect();
                if !surveys::validate_question_keys(profile, &keys)
                    || obj.values().any(|q| {
                        q.get("min").and_then(Value::as_i64) != Some(profile.min_value)
                            || q.get("max").and_then(Value::as_i64) != Some(profile.max_value)
                    })
                {
                    return Err(ApiError::unprocessable(format!(
                        "Questions do not match the {} item structure",
                        profile.name
                    )));
                }
            }
        }
        let existing: Option<(i64, Option<String>)> = conn
            .query_row(
                "SELECT current_version, scoring FROM instruments WHERE id = ?1",
                params![instrument_id],
                |r| Ok((r.get(0)?, r.get(1)?)),
            )
            .optional()?;
        let version = if let Some((cur, old_scoring)) = existing {
            if old_scoring.as_deref() != scoring {
                return Err(ApiError::conflict(
                    "An instrument's scoring profile cannot change between versions",
                ));
            }
            conn.execute(
                "UPDATE instruments SET current_version = ?1, title = ?2 WHERE id = ?3",
                params![cur + 1, title, instrument_id],
            )?;
            cur + 1
        } else {
            conn.execute(
                "INSERT INTO instruments (id, title, current_version, active, scoring) VALUES (?1, ?2, 1, 1, ?3)",
                params![instrument_id, title, scoring],
            )?;
            1
        };
        conn.execute(
            "INSERT INTO instrument_versions (instrument_id, version, questions_json, created_at) VALUES (?1, ?2, ?3, ?4)",
            params![instrument_id, version, canonical_json(&questions), isoformat(utcnow())],
        )?;
        audit::record(
            &conn,
            &p.organization_id,
            &p.id,
            "instrument.version",
            "instrument",
            format!("{instrument_id}@{version}"),
            "success",
        )?;
        Ok(json!({"id": instrument_id, "version": version}))
    }

    pub fn verify_audit(&self, p: &Principal) -> Result<Value, ApiError> {
        let conn = self
            .conn
            .lock()
            .map_err(|_| ApiError::Internal("lock".into()))?;
        self.require_cap_public(&conn, p, "audit.verify")?;
        let st = audit::verify_chain(&conn)?;
        Ok(json!({"valid": st.valid, "checked": st.checked, "first_bad_id": st.first_bad_id}))
    }

    pub fn trends(
        &self,
        p: &Principal,
        patient_id: &str,
        instrument_id: &str,
    ) -> Result<Value, ApiError> {
        let conn = self
            .conn
            .lock()
            .map_err(|_| ApiError::Internal("lock".into()))?;
        self.require_cap_public(&conn, p, "results.read")?;
        if !auth::active_relationship(&conn, &p.organization_id, &p.id, patient_id)? {
            audit::record_denied(
                &conn,
                &p.organization_id,
                &p.id,
                "trend.read",
                "patient",
                patient_id,
            )?;
            return Err(ApiError::not_found("Patient not found"));
        }
        let scoring: Option<Option<String>> = conn
            .query_row(
                "SELECT scoring FROM instruments WHERE id = ?1",
                params![instrument_id],
                |r| r.get(0),
            )
            .optional()?;
        let profile = scoring.flatten().and_then(|s| surveys::profile(Some(&s)));
        let Some(profile) = profile else {
            return Err(ApiError::not_found("No trend profile for this instrument"));
        };
        let mut stmt = conn.prepare(
            "SELECT a.id, a.instrument_version, r.submitted_at, r.demo_score, r.reviewed_at
             FROM assignments a JOIN responses r ON r.assignment_id = a.id
             WHERE a.patient_id = ?1 AND a.organization_id = ?2 AND a.instrument_id = ?3
             ORDER BY r.submitted_at",
        )?;
        let rows = stmt.query_map(params![patient_id, p.organization_id, instrument_id], |r| {
            Ok((
                r.get::<_, i64>(0)?,
                r.get::<_, i64>(1)?,
                r.get::<_, String>(2)?,
                r.get::<_, i64>(3)?,
                r.get::<_, Option<String>>(4)?,
            ))
        })?;
        let mut points = Vec::new();
        let mut prev: Option<i64> = None;
        for row in rows {
            let (aid, ver, submitted, score, reviewed) = row?;
            let change = prev.map(|p| score - p);
            points.push(json!({
                "assignment_id": aid,
                "instrument_version": ver,
                "submitted_at": submitted,
                "score": score,
                "band": surveys::band(profile, score),
                "change_from_previous": change,
                "meets_mid": change.map(|c| c.abs() >= profile.mid).unwrap_or(false),
                "review_status": if reviewed.is_some() { "reviewed" } else { "patient-reported, not reviewed" }
            }));
            prev = Some(score);
        }
        audit::record(
            &conn,
            &p.organization_id,
            &p.id,
            "trend.read",
            "patient",
            patient_id,
            "success",
        )?;
        let bands: Vec<Value> = profile
            .bands
            .iter()
            .map(|(lo, hi, label)| json!({"min": lo, "max": hi, "label": label}))
            .collect();
        Ok(json!({
            "instrument": profile.name,
            "label": surveys::TREND_LABEL,
            "bands": bands,
            "minimal_important_difference": profile.mid,
            "points": points
        }))
    }

    pub fn list_instruments(&self, p: &Principal) -> Result<Value, ApiError> {
        let conn = self
            .conn
            .lock()
            .map_err(|_| ApiError::Internal("lock".into()))?;
        self.require_cap_public(&conn, p, "surveys.assign")?;
        let mut stmt = conn.prepare("SELECT id, title, current_version, scoring FROM instruments WHERE active = 1 ORDER BY id")?;
        let rows = stmt.query_map([], |r| {
            Ok(json!({
                "id": r.get::<_, String>(0)?,
                "title": r.get::<_, String>(1)?,
                "version": r.get::<_, i64>(2)?,
                "scoring": r.get::<_, Option<String>>(3)?
            }))
        })?;
        Ok(Value::Array(rows.filter_map(Result::ok).collect()))
    }

    pub fn staff_alerts(
        &self,
        p: &Principal,
        include_acknowledged: bool,
    ) -> Result<Value, ApiError> {
        if p.role == "patient" {
            return Err(ApiError::forbidden("Insufficient role"));
        }
        let conn = self
            .conn
            .lock()
            .map_err(|_| ApiError::Internal("lock".into()))?;
        let sql = if include_acknowledged {
            "SELECT id, kind, priority, patient_id, ref, detail_json, created_at, acknowledged_at FROM care_alerts WHERE recipient_id = ?1 AND organization_id = ?2 ORDER BY id"
        } else {
            "SELECT id, kind, priority, patient_id, ref, detail_json, created_at, acknowledged_at FROM care_alerts WHERE recipient_id = ?1 AND organization_id = ?2 AND acknowledged_at IS NULL ORDER BY id"
        };
        let mut stmt = conn.prepare(sql)?;
        let rows = stmt.query_map(params![p.id, p.organization_id], |r| {
            let detail: String = r.get(5)?;
            Ok(json!({
                "id": r.get::<_, i64>(0)?,
                "kind": r.get::<_, String>(1)?,
                "priority": r.get::<_, String>(2)?,
                "patient_id": r.get::<_, Option<String>>(3)?,
                "ref": r.get::<_, String>(4)?,
                "detail": serde_json::from_str::<Value>(&detail).unwrap_or(json!({})),
                "created_at": r.get::<_, String>(6)?,
                "acknowledged_at": r.get::<_, Option<String>>(7)?
            }))
        })?;
        let out: Vec<Value> = rows.filter_map(Result::ok).collect();
        audit::record(
            &conn,
            &p.organization_id,
            &p.id,
            "alerts.list",
            "person",
            &p.id,
            "success",
        )?;
        Ok(Value::Array(out))
    }

    pub fn ack_alert(&self, p: &Principal, alert_id: i64) -> Result<Value, ApiError> {
        let conn = self
            .conn
            .lock()
            .map_err(|_| ApiError::Internal("lock".into()))?;
        let row: Option<(String, String, Option<String>)> = conn
            .query_row(
                "SELECT recipient_id, organization_id, acknowledged_at FROM care_alerts WHERE id = ?1",
                params![alert_id],
                |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
            )
            .optional()?;
        match row {
            Some((recipient, org, ack)) if recipient == p.id && org == p.organization_id => {
                let acknowledged_at = if ack.is_none() {
                    let now = isoformat(utcnow());
                    conn.execute(
                        "UPDATE care_alerts SET acknowledged_by = ?1, acknowledged_at = ?2 WHERE id = ?3",
                        params![p.id, now, alert_id],
                    )?;
                    audit::record(
                        &conn,
                        &p.organization_id,
                        &p.id,
                        "alert.acknowledge",
                        "care_alert",
                        alert_id,
                        "success",
                    )?;
                    Some(now)
                } else {
                    ack
                };
                Ok(json!({"id": alert_id, "acknowledged_at": acknowledged_at}))
            }
            _ => Err(ApiError::not_found("Alert not found")),
        }
    }

    pub fn patient_notices(&self, p: &Principal) -> Result<Value, ApiError> {
        auth::require_role(p, &["patient"])?;
        let conn = self
            .conn
            .lock()
            .map_err(|_| ApiError::Internal("lock".into()))?;
        let mut stmt = conn.prepare("SELECT id, kind, created_at FROM patient_notices WHERE patient_id = ?1 ORDER BY id DESC")?;
        let rows = stmt.query_map(params![p.id], |r| {
            let kind: String = r.get(1)?;
            Ok(json!({
                "id": r.get::<_, i64>(0)?,
                "kind": kind,
                "text": safety::notice_text(&kind).unwrap_or(""),
                "created_at": r.get::<_, String>(2)?
            }))
        })?;
        Ok(Value::Array(rows.filter_map(Result::ok).collect()))
    }

    pub fn safety_minimums(&self) -> Value {
        json!({"locked_minimums": orgconfig::locked_minimums(), "emergency_notice": EMERGENCY_NOTICE})
    }

    pub fn get_org_config(&self, p: &Principal) -> Result<Value, ApiError> {
        let conn = self
            .conn
            .lock()
            .map_err(|_| ApiError::Internal("lock".into()))?;
        self.require_cap_public(&conn, p, "settings.manage")?;
        let row: Option<(i64, String, String, String, String, String)> = conn
            .query_row(
                "SELECT version, accepted_by, accepted_by_name, accepted_by_title, accepted_at, settings_sha256 FROM org_configurations WHERE organization_id = ?1 ORDER BY version DESC LIMIT 1",
                params![p.organization_id],
                |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?, r.get(4)?, r.get(5)?)),
            )
            .optional()?;
        let settings = self.effective(&conn, &p.organization_id)?;
        let out = match row {
            Some((version, by, name, title, at, sha)) => json!({
                "organization_id": p.organization_id,
                "version": version,
                "configured": true,
                "accepted_by": by,
                "accepted_by_name": name,
                "accepted_by_title": title,
                "accepted_at": at,
                "settings_sha256": sha,
                "settings": settings.to_value(),
                "locked_minimums": locked_keys(),
                "ai_features": crate::ai::status_payload(&self.settings, &settings)
            }),
            None => json!({
                "organization_id": p.organization_id,
                "version": 0,
                "configured": false,
                "accepted_by": null,
                "accepted_by_name": null,
                "accepted_by_title": null,
                "accepted_at": null,
                "settings_sha256": settings.sha256(),
                "settings": settings.to_value(),
                "locked_minimums": locked_keys(),
                "ai_features": crate::ai::status_payload(&self.settings, &settings)
            }),
        };
        audit::record(
            &conn,
            &p.organization_id,
            &p.id,
            "org_config.read",
            "org_config",
            out["version"].as_i64().unwrap_or(0),
            "success",
        )?;
        Ok(out)
    }

    pub fn accept_org_config(&self, p: &Principal, payload: &Value) -> Result<Value, ApiError> {
        let conn = self
            .conn
            .lock()
            .map_err(|_| ApiError::Internal("lock".into()))?;
        self.require_cap_public(&conn, p, "settings.manage")?;
        if payload.get("attestation") != Some(&Value::Bool(true)) {
            return Err(ApiError::Validation {
                errors: vec![json!({"loc": ["body", "attestation"], "type": "literal_error"})],
            });
        }
        let settings =
            orgconfig::OrgSettings::parse(payload.get("settings").unwrap_or(&json!({})))?;
        let prev: Option<i64> = conn
            .query_row(
                "SELECT version FROM org_configurations WHERE organization_id = ?1 ORDER BY version DESC LIMIT 1",
                params![p.organization_id],
                |r| r.get(0),
            )
            .optional()?;
        let version = prev.unwrap_or(0) + 1;
        if let Some(expected) = payload.get("expected_version").and_then(Value::as_i64) {
            if expected != version - 1 {
                return Err(ApiError::conflict(
                    "Configuration changed since it was read; reload and retry",
                ));
            }
        }
        let name = clean_text(
            payload
                .get("accepted_by_name")
                .and_then(Value::as_str)
                .unwrap_or(""),
        );
        let title = clean_text(
            payload
                .get("accepted_by_title")
                .and_then(Value::as_str)
                .unwrap_or(""),
        );
        let now = isoformat(utcnow());
        conn.execute(
            "INSERT INTO org_configurations (organization_id, version, settings_json, settings_sha256, accepted_by, accepted_by_name, accepted_by_title, accepted_at)
             VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8)",
            params![p.organization_id, version, settings.canonical(), settings.sha256(), p.id, name, title, now],
        )?;
        audit::record(
            &conn,
            &p.organization_id,
            &p.id,
            "org_config.accept",
            "org_config",
            version,
            "success",
        )?;
        Ok(json!({
            "organization_id": p.organization_id,
            "version": version,
            "configured": true,
            "accepted_by": p.id,
            "accepted_by_name": name,
            "accepted_by_title": title,
            "accepted_at": now,
            "settings_sha256": settings.sha256(),
            "settings": settings.to_value(),
            "locked_minimums": locked_keys(),
            "ai_features": crate::ai::status_payload(&self.settings, &settings)
        }))
    }
}

fn locked_keys() -> Value {
    let mut keys: Vec<String> = orgconfig::locked_minimums()
        .as_object()
        .map(|o| o.keys().cloned().collect())
        .unwrap_or_default();
    keys.sort();
    json!(keys)
}
