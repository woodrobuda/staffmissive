// Copyright 2026 Roy Woods
use crate::audit;
use crate::auth::{self, Principal};
use crate::clock::{isoformat, parse_dt, utcnow};
use crate::config::Settings;
use crate::crypto::{canonical_json, sha256_hex, FieldCipher};
use crate::db;
use crate::error::ApiError;
use crate::orgconfig::OrgSettings;
use crate::policy;
use crate::safety;
use crate::seed;
use crate::surveys;
use crate::NOTICE;
use rusqlite::{params, Connection, OptionalExtension};
use serde_json::{json, Map, Value};
use std::sync::Mutex;

type PatientAssignmentRow = (i64, String, String, i64, String, Option<String>, String);

pub struct App {
    pub settings: Settings,
    pub conn: Mutex<Connection>,
    pub cipher: FieldCipher,
}

impl App {
    pub fn new(settings: Settings) -> Result<Self, ApiError> {
        settings.validate_for_startup()?;
        let conn = db::open(&settings.database_url)?;
        let cipher = if settings.encryption_keys.is_empty() {
            FieldCipher::ephemeral()
        } else {
            FieldCipher::new(&settings.encryption_keys, &settings.fingerprint_key)?
        };
        if settings.seed_demo_data {
            if settings.is_production() {
                return Err(ApiError::Internal(
                    "Refusing to seed demo data outside development/test".into(),
                ));
            }
            seed::seed_demo(&conn)?;
        }
        Ok(Self {
            settings,
            conn: Mutex::new(conn),
            cipher,
        })
    }

    pub fn test() -> Result<Self, ApiError> {
        Self::new(Settings::test_defaults())
    }

    fn conn(&self) -> Result<std::sync::MutexGuard<'_, Connection>, ApiError> {
        self.conn
            .lock()
            .map_err(|_| ApiError::Internal("database lock poisoned".into()))
    }

    pub fn effective(&self, conn: &Connection, org: &str) -> Result<OrgSettings, ApiError> {
        let row: Option<String> = conn
            .query_row(
                "SELECT settings_json FROM org_configurations WHERE organization_id = ?1 ORDER BY version DESC LIMIT 1",
                params![org],
                |r| r.get(0),
            )
            .optional()?;
        match row {
            Some(raw) => OrgSettings::parse(&serde_json::from_str(&raw)?),
            None => Ok(OrgSettings::default()),
        }
    }

    fn require_cap(
        &self,
        conn: &Connection,
        p: &Principal,
        cap: &str,
    ) -> Result<OrgSettings, ApiError> {
        let settings = self.effective(conn, &p.organization_id)?;
        if policy::has_cap(&p.role, &settings, cap) {
            Ok(settings)
        } else {
            Err(ApiError::forbidden("Insufficient role"))
        }
    }

    pub fn health(&self) -> Value {
        json!({"status": "ok", "version": crate::VERSION})
    }

    pub fn ready(&self) -> Result<Value, ApiError> {
        let conn = self.conn()?;
        conn.query_row("SELECT 1", [], |_| Ok(()))?;
        Ok(json!({"status": "ready"}))
    }

    pub fn me(&self, p: &Principal) -> Result<Value, ApiError> {
        let conn = self.conn()?;
        let settings = self.effective(&conn, &p.organization_id)?;
        let mut caps: Vec<String> = policy::capabilities(&p.role, &settings)
            .into_iter()
            .collect();
        caps.sort();
        Ok(json!({
            "id": p.id,
            "role": p.role,
            "organization_id": p.organization_id,
            "capabilities": caps
        }))
    }

    pub fn provider_patients(&self, p: &Principal) -> Result<Value, ApiError> {
        let conn = self.conn()?;
        self.require_cap(&conn, p, "patients.list")?;
        let mut stmt = conn.prepare(
            "SELECT p.id, p.organization_id FROM people p
             JOIN care_relationships r ON r.patient_id = p.id
             WHERE r.provider_id = ?1 AND r.active = 1 AND r.organization_id = ?2
               AND p.organization_id = ?2 AND p.is_active = 1",
        )?;
        let rows = stmt.query_map(params![p.id, p.organization_id], |r| {
            Ok(json!({"id": r.get::<_, String>(0)?, "organization_id": r.get::<_, String>(1)?}))
        })?;
        let mut out = Vec::new();
        for row in rows {
            out.push(row?);
        }
        audit::record(
            &conn,
            &p.organization_id,
            &p.id,
            "patients.list",
            "person",
            &p.id,
            "success",
        )?;
        Ok(Value::Array(out))
    }

    fn assignment_out(
        id: i64,
        instrument_id: &str,
        version: i64,
        status: &str,
        due_at: Option<String>,
        replay: bool,
    ) -> Value {
        json!({
            "id": id,
            "instrument_id": instrument_id,
            "instrument_version": version,
            "status": status,
            "due_at": due_at,
            "idempotent_replay": replay
        })
    }

    pub fn assign(
        &self,
        p: &Principal,
        instrument_id: &str,
        payload: &Value,
    ) -> Result<Value, ApiError> {
        let conn = self.conn()?;
        self.require_cap(&conn, p, "surveys.assign")?;
        let patient_id = payload
            .get("patient_id")
            .and_then(Value::as_str)
            .ok_or_else(|| ApiError::Validation {
                errors: vec![json!({"loc": ["body", "patient_id"], "type": "missing"})],
            })?;
        let key = payload
            .get("idempotency_key")
            .and_then(Value::as_str)
            .ok_or_else(|| ApiError::Validation {
                errors: vec![json!({"loc": ["body", "idempotency_key"], "type": "missing"})],
            })?;
        if key.len() < 8 || key.len() > 120 {
            return Err(ApiError::Validation {
                errors: vec![
                    json!({"loc": ["body", "idempotency_key"], "type": "string_too_short"}),
                ],
            });
        }
        let due_at = payload
            .get("due_at")
            .and_then(Value::as_str)
            .map(str::to_string);
        let patient = auth::org_person(&conn, &p.organization_id, patient_id, &["patient"])?;
        if patient.is_none()
            || !auth::active_relationship(&conn, &p.organization_id, &p.id, patient_id)?
        {
            audit::record_denied(
                &conn,
                &p.organization_id,
                &p.id,
                "assignment.create",
                "patient",
                patient_id,
            )?;
            return Err(ApiError::not_found("Patient not found"));
        }
        let inst: Option<(i64, i64)> = conn
            .query_row(
                "SELECT current_version, active FROM instruments WHERE id = ?1",
                params![instrument_id],
                |r| Ok((r.get(0)?, r.get(1)?)),
            )
            .optional()?;
        let Some((version, active)) = inst else {
            return Err(ApiError::not_found("Instrument not found"));
        };
        if active != 1 {
            return Err(ApiError::not_found("Instrument not found"));
        }
        let status = patient.unwrap().2;
        if status != "active" {
            return Err(ApiError::conflict(format!(
                "Patient is {status}; surveys are stopped"
            )));
        }
        if let Some(due) = &due_at {
            if let Some(dt) = parse_dt(due) {
                if dt <= utcnow() {
                    return Err(ApiError::unprocessable("due_at must be in the future"));
                }
            }
        }
        let fp_src = json!({"patient": patient_id, "instrument": instrument_id, "due": due_at});
        let fp = sha256_hex(canonical_json(&fp_src).as_bytes());
        if let Some(prev) = self.replay_assignment(&conn, &p.id, key, &fp)? {
            return Ok(prev);
        }
        let now = isoformat(utcnow());
        conn.execute(
            "INSERT INTO assignments (organization_id, provider_id, patient_id, instrument_id, instrument_version, idempotency_key, request_fingerprint, status, due_at, created_at)
             VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, 'assigned', ?8, ?9)",
            params![p.organization_id, p.id, patient_id, instrument_id, version, key, fp, due_at, now],
        )?;
        let id = conn.last_insert_rowid();
        audit::record(
            &conn,
            &p.organization_id,
            &p.id,
            "assignment.create",
            "assignment",
            id,
            "success",
        )?;
        Ok(Self::assignment_out(
            id,
            instrument_id,
            version,
            "assigned",
            due_at,
            false,
        ))
    }

    fn replay_assignment(
        &self,
        conn: &Connection,
        provider_id: &str,
        key: &str,
        fp: &str,
    ) -> Result<Option<Value>, ApiError> {
        let row = conn
            .query_row(
                "SELECT id, instrument_id, instrument_version, status, due_at, request_fingerprint FROM assignments WHERE provider_id = ?1 AND idempotency_key = ?2",
                params![provider_id, key],
                |r| {
                    Ok((
                        r.get::<_, i64>(0)?,
                        r.get::<_, String>(1)?,
                        r.get::<_, i64>(2)?,
                        r.get::<_, String>(3)?,
                        r.get::<_, Option<String>>(4)?,
                        r.get::<_, String>(5)?,
                    ))
                },
            )
            .optional()?;
        match row {
            Some((id, iid, ver, status, due, old_fp)) => {
                if old_fp != fp {
                    Err(ApiError::conflict(
                        "Idempotency key reused with a different request",
                    ))
                } else {
                    Ok(Some(Self::assignment_out(
                        id, &iid, ver, &status, due, true,
                    )))
                }
            }
            None => Ok(None),
        }
    }

    pub fn cancel_assignment(&self, p: &Principal, assignment_id: i64) -> Result<Value, ApiError> {
        let conn = self.conn()?;
        self.require_cap(&conn, p, "surveys.assign")?;
        let row = conn
            .query_row(
                "SELECT provider_id, organization_id, instrument_id, instrument_version, status, due_at FROM assignments WHERE id = ?1",
                params![assignment_id],
                |r| {
                    Ok((
                        r.get::<_, String>(0)?,
                        r.get::<_, String>(1)?,
                        r.get::<_, String>(2)?,
                        r.get::<_, i64>(3)?,
                        r.get::<_, String>(4)?,
                        r.get::<_, Option<String>>(5)?,
                    ))
                },
            )
            .optional()?;
        let Some((provider, org, iid, ver, status, due)) = row else {
            return Err(ApiError::not_found("Assignment not found"));
        };
        if provider != p.id || org != p.organization_id {
            return Err(ApiError::not_found("Assignment not found"));
        }
        if status != "assigned" {
            return Err(ApiError::conflict(format!(
                "Cannot cancel an assignment in status '{status}'"
            )));
        }
        conn.execute(
            "UPDATE assignments SET status = 'cancelled' WHERE id = ?1",
            params![assignment_id],
        )?;
        audit::record(
            &conn,
            &p.organization_id,
            &p.id,
            "assignment.cancel",
            "assignment",
            assignment_id,
            "success",
        )?;
        Ok(Self::assignment_out(
            assignment_id,
            &iid,
            ver,
            "cancelled",
            due,
            false,
        ))
    }

    fn patient_assignment(
        &self,
        conn: &Connection,
        p: &Principal,
        assignment_id: i64,
    ) -> Result<PatientAssignmentRow, ApiError> {
        let row = conn
            .query_row(
                "SELECT id, provider_id, patient_id, instrument_id, instrument_version, status, due_at, organization_id FROM assignments WHERE id = ?1",
                params![assignment_id],
                |r| {
                    Ok((
                        r.get::<_, i64>(0)?,
                        r.get::<_, String>(1)?,
                        r.get::<_, String>(2)?,
                        r.get::<_, String>(3)?,
                        r.get::<_, i64>(4)?,
                        r.get::<_, String>(5)?,
                        r.get::<_, Option<String>>(6)?,
                        r.get::<_, String>(7)?,
                    ))
                },
            )
            .optional()?;
        match row {
            Some((id, provider, patient, iid, ver, status, due, org))
                if patient == p.id
                    && org == p.organization_id
                    && auth::active_relationship(
                        conn,
                        &p.organization_id,
                        &provider,
                        p.id.as_str(),
                    )? =>
            {
                Ok((id, iid, status, ver, provider, due, patient))
            }
            _ => {
                audit::record_denied(
                    conn,
                    &p.organization_id,
                    &p.id,
                    "assignment.access",
                    "assignment",
                    assignment_id,
                )?;
                Err(ApiError::not_found("Assignment not found"))
            }
        }
    }

    fn pinned_questions(
        &self,
        conn: &Connection,
        instrument_id: &str,
        version: i64,
    ) -> Result<Value, ApiError> {
        let raw: Option<String> = conn
            .query_row(
                "SELECT questions_json FROM instrument_versions WHERE instrument_id = ?1 AND version = ?2",
                params![instrument_id, version],
                |r| r.get(0),
            )
            .optional()?;
        match raw {
            Some(s) => Ok(serde_json::from_str(&s)?),
            None => Err(ApiError::conflict("Pinned instrument version missing")),
        }
    }

    pub fn patient_assignments(
        &self,
        p: &Principal,
        limit: i64,
        offset: i64,
    ) -> Result<Value, ApiError> {
        auth::require_role(p, &["patient"])?;
        let conn = self.conn()?;
        let mut stmt = conn.prepare(
            "SELECT id, instrument_id, instrument_version, status, due_at FROM assignments
             WHERE patient_id = ?1 AND organization_id = ?2 ORDER BY id LIMIT ?3 OFFSET ?4",
        )?;
        let rows = stmt.query_map(params![p.id, p.organization_id, limit, offset], |r| {
            Ok(Self::assignment_out(
                r.get(0)?,
                &r.get::<_, String>(1)?,
                r.get(2)?,
                &r.get::<_, String>(3)?,
                r.get(4)?,
                false,
            ))
        })?;
        let mut out = Vec::new();
        for row in rows {
            out.push(row?);
        }
        Ok(Value::Array(out))
    }

    pub fn patient_assignment_get(
        &self,
        p: &Principal,
        assignment_id: i64,
    ) -> Result<Value, ApiError> {
        auth::require_role(p, &["patient"])?;
        let conn = self.conn()?;
        let (id, iid, status, ver, _, due, _) = self.patient_assignment(&conn, p, assignment_id)?;
        let questions = self.pinned_questions(&conn, &iid, ver)?;
        audit::record(
            &conn,
            &p.organization_id,
            &p.id,
            "assignment.read",
            "assignment",
            id,
            "success",
        )?;
        let mut out = Self::assignment_out(id, &iid, ver, &status, due, false);
        out.as_object_mut()
            .unwrap()
            .insert("questions".into(), questions);
        Ok(out)
    }

    fn answers_map(payload: &Value) -> Result<Map<String, Value>, ApiError> {
        payload
            .get("answers")
            .and_then(Value::as_object)
            .cloned()
            .ok_or_else(|| ApiError::Validation {
                errors: vec![json!({"loc": ["body", "answers"], "type": "missing"})],
            })
    }

    fn validate_answers(
        questions: &Value,
        answers: &Map<String, Value>,
        partial: bool,
    ) -> Result<(), ApiError> {
        let q = questions
            .as_object()
            .ok_or_else(|| ApiError::Internal("bad questions".into()))?;
        if !partial && answers.len() != q.len() {
            return Err(ApiError::unprocessable(
                "Answer set does not match the pinned instrument version",
            ));
        }
        for (key, value) in answers {
            let Some(spec) = q.get(key) else {
                return Err(ApiError::unprocessable(if partial {
                    "Unknown question key"
                } else {
                    "Answer set does not match the pinned instrument version"
                }));
            };
            let Some(n) = value.as_i64() else {
                return Err(ApiError::Validation {
                    errors: vec![json!({"loc": ["body", "answers", key], "type": "int_type"})],
                });
            };
            let min = spec.get("min").and_then(Value::as_i64).unwrap_or(0);
            let max = spec.get("max").and_then(Value::as_i64).unwrap_or(0);
            if n < min || n > max {
                return Err(ApiError::unprocessable(format!(
                    "Answer out of range for {key}"
                )));
            }
        }
        if !partial {
            for key in q.keys() {
                if !answers.contains_key(key) {
                    return Err(ApiError::unprocessable(
                        "Answer set does not match the pinned instrument version",
                    ));
                }
            }
        }
        Ok(())
    }

    pub fn submit_response(
        &self,
        p: &Principal,
        assignment_id: i64,
        payload: &Value,
    ) -> Result<Value, ApiError> {
        auth::require_role(p, &["patient"])?;
        let conn = self.conn()?;
        let (id, iid, status, ver, provider, due, _) =
            self.patient_assignment(&conn, p, assignment_id)?;
        let answers = Self::answers_map(payload)?;
        for v in answers.values() {
            if !v.is_i64() && !v.is_u64() {
                return Err(ApiError::Validation {
                    errors: vec![json!({"loc": ["body", "answers"], "type": "int_type"})],
                });
            }
        }
        let canonical = canonical_json(&Value::Object(answers.clone()));
        let fp = self.cipher.fingerprint(&format!("{id}:{canonical}"));
        if let Some(prev) = self.replay_response(&conn, id, &fp)? {
            return Ok(prev);
        }
        if status != "assigned" {
            return Err(ApiError::conflict(format!("Assignment is {status}")));
        }
        if let Some(due) = due {
            if let Some(dt) = parse_dt(&due) {
                if utcnow() > dt {
                    return Err(ApiError::conflict("Assignment is past due"));
                }
            }
        }
        let questions = self.pinned_questions(&conn, &iid, ver)?;
        Self::validate_answers(&questions, &answers, false)?;
        let score: i64 = answers.values().filter_map(Value::as_i64).sum();
        let scoring: Option<String> = conn
            .query_row(
                "SELECT scoring FROM instruments WHERE id = ?1",
                params![iid],
                |r| r.get(0),
            )
            .optional()?
            .flatten();
        let profile = surveys::profile(scoring.as_deref());
        let crisis = surveys::self_harm_positive(profile, &answers);
        let ct = self.cipher.encrypt(&canonical)?;
        let now = isoformat(utcnow());
        conn.execute(
            "INSERT INTO responses (assignment_id, answers_ciphertext, answers_fingerprint, demo_score, submitted_at) VALUES (?1, ?2, ?3, ?4, ?5)",
            params![id, ct, fp, score, now],
        )?;
        let rid = conn.last_insert_rowid();
        conn.execute(
            "UPDATE assignments SET status = 'completed' WHERE id = ?1",
            params![id],
        )?;
        audit::record(
            &conn,
            &p.organization_id,
            &p.id,
            "response.submit",
            "assignment",
            id,
            "success",
        )?;
        if crisis {
            let settings = self.effective(&conn, &p.organization_id)?;
            safety::self_harm_alert(
                &conn,
                &p.organization_id,
                id,
                &iid,
                &provider,
                &p.id,
                &p.id,
                &settings,
            )?;
        }
        let mut out = json!({"id": rid, "idempotent_replay": false});
        if profile.is_none() {
            out["score"] = json!(score);
            out["notice"] = json!(NOTICE);
        } else {
            out["notice"] = json!("Thank you. Your care team will review your answers.");
        }
        if crisis {
            out["crisis"] = surveys::crisis_response();
        }
        Ok(out)
    }

    fn replay_response(
        &self,
        conn: &Connection,
        assignment_id: i64,
        fp: &str,
    ) -> Result<Option<Value>, ApiError> {
        let row = conn
            .query_row(
                "SELECT id, demo_score, answers_fingerprint FROM responses WHERE assignment_id = ?1",
                params![assignment_id],
                |r| Ok((r.get::<_, i64>(0)?, r.get::<_, i64>(1)?, r.get::<_, String>(2)?)),
            )
            .optional()?;
        match row {
            Some((id, score, old)) => {
                if old != fp {
                    Err(ApiError::conflict(
                        "A different response was already submitted",
                    ))
                } else {
                    Ok(Some(
                        json!({"id": id, "score": score, "idempotent_replay": true, "notice": NOTICE}),
                    ))
                }
            }
            None => Ok(None),
        }
    }

    pub fn save_progress(
        &self,
        p: &Principal,
        assignment_id: i64,
        payload: &Value,
    ) -> Result<Value, ApiError> {
        auth::require_role(p, &["patient"])?;
        let conn = self.conn()?;
        let (id, iid, status, ver, provider, _, _) =
            self.patient_assignment(&conn, p, assignment_id)?;
        if status != "assigned" {
            return Err(ApiError::conflict(format!("Assignment is {status}")));
        }
        let answers = Self::answers_map(payload)?;
        let questions = self.pinned_questions(&conn, &iid, ver)?;
        Self::validate_answers(&questions, &answers, true)?;
        let existing: Option<(i64, Vec<u8>)> = conn
            .query_row(
                "SELECT id, answers_ciphertext FROM survey_progress WHERE assignment_id = ?1",
                params![id],
                |r| Ok((r.get(0)?, r.get(1)?)),
            )
            .optional()?;
        let mut merged = if let Some((_, ct)) = &existing {
            let raw = self.cipher.decrypt(ct)?;
            serde_json::from_str::<Map<String, Value>>(&raw).unwrap_or_default()
        } else {
            Map::new()
        };
        for (k, v) in answers {
            merged.insert(k, v);
        }
        let last_item = payload.get("last_item").and_then(Value::as_str);
        let ct = self
            .cipher
            .encrypt(&canonical_json(&Value::Object(merged.clone())))?;
        let now = isoformat(utcnow());
        if existing.is_some() {
            conn.execute(
                "UPDATE survey_progress SET answers_ciphertext = ?1, answered_count = ?2, last_item = ?3, updated_at = ?4 WHERE assignment_id = ?5",
                params![ct, merged.len() as i64, last_item, now, id],
            )?;
        } else {
            conn.execute(
                "INSERT INTO survey_progress (assignment_id, answers_ciphertext, answered_count, last_item, updated_at) VALUES (?1, ?2, ?3, ?4, ?5)",
                params![id, ct, merged.len() as i64, last_item, now],
            )?;
        }
        audit::record(
            &conn,
            &p.organization_id,
            &p.id,
            "response.progress",
            "assignment",
            id,
            "success",
        )?;
        let scoring: Option<String> = conn
            .query_row(
                "SELECT scoring FROM instruments WHERE id = ?1",
                params![iid],
                |r| r.get(0),
            )
            .optional()?
            .flatten();
        let profile = surveys::profile(scoring.as_deref());
        let crisis = surveys::self_harm_positive(profile, &merged);
        if crisis {
            let settings = self.effective(&conn, &p.organization_id)?;
            safety::self_harm_alert(
                &conn,
                &p.organization_id,
                id,
                &iid,
                &provider,
                &p.id,
                &p.id,
                &settings,
            )?;
        }
        let total = questions.as_object().map(|o| o.len()).unwrap_or(0);
        let mut out = json!({"assignment_id": id, "answered": merged.len(), "total": total});
        if crisis {
            out["crisis"] = surveys::crisis_response();
        }
        Ok(out)
    }

    pub fn get_result(&self, p: &Principal, assignment_id: i64) -> Result<Value, ApiError> {
        let conn = self.conn()?;
        self.require_cap(&conn, p, "results.read")?;
        let row = conn
            .query_row(
                "SELECT provider_id, organization_id, patient_id, instrument_version FROM assignments WHERE id = ?1",
                params![assignment_id],
                |r| Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?, r.get::<_, String>(2)?, r.get::<_, i64>(3)?)),
            )
            .optional()?;
        let Some((provider, org, patient, ver)) = row else {
            audit::record_denied(
                &conn,
                &p.organization_id,
                &p.id,
                "result.read",
                "assignment",
                assignment_id,
            )?;
            return Err(ApiError::not_found("Result not found"));
        };
        if provider != p.id
            || org != p.organization_id
            || !auth::active_relationship(&conn, &p.organization_id, &p.id, &patient)?
        {
            audit::record_denied(
                &conn,
                &p.organization_id,
                &p.id,
                "result.read",
                "assignment",
                assignment_id,
            )?;
            return Err(ApiError::not_found("Result not found"));
        }
        let resp = conn
            .query_row(
                "SELECT id, demo_score, answers_fingerprint, submitted_at, reviewed_by, reviewed_at FROM responses WHERE assignment_id = ?1",
                params![assignment_id],
                |r| {
                    Ok((
                        r.get::<_, i64>(0)?,
                        r.get::<_, i64>(1)?,
                        r.get::<_, String>(2)?,
                        r.get::<_, String>(3)?,
                        r.get::<_, Option<String>>(4)?,
                        r.get::<_, Option<String>>(5)?,
                    ))
                },
            )
            .optional()?;
        let Some((rid, score, fp, submitted, mut reviewed_by, reviewed_at)) = resp else {
            return Err(ApiError::not_found("Result not available"));
        };
        let first = reviewed_at.is_none();
        if first {
            let now = isoformat(utcnow());
            conn.execute(
                "UPDATE responses SET reviewed_by = ?1, reviewed_at = ?2 WHERE id = ?3",
                params![p.id, now, rid],
            )?;
            reviewed_by = Some(p.id.clone());
        }
        audit::record(
            &conn,
            &p.organization_id,
            &p.id,
            "result.read",
            "response",
            rid,
            "success",
        )?;
        Ok(json!({
            "review_status": if first { "patient-reported, not reviewed" } else { "reviewed" },
            "reviewed_by": reviewed_by,
            "assignment_id": assignment_id,
            "patient_id": patient,
            "instrument_version": ver,
            "score": score,
            "answers_fingerprint": fp,
            "submitted_at": submitted,
            "notice": NOTICE
        }))
    }
}
