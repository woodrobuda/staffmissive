// Copyright 2026 Roy Woods
use crate::app::App;
use crate::auth::{self, Principal};
use crate::error::ApiError;
use crate::orgconfig::EMERGENCY_NOTICE;
use axum::body::Bytes;
use axum::extract::{Path, Query, State};
use axum::http::{HeaderMap, StatusCode};
use axum::response::{IntoResponse, Response};
use axum::routing::{get, post};
use axum::{Json, Router};
use serde::Deserialize;
use serde_json::{json, Value};
use std::sync::Arc;

#[derive(Clone)]
pub struct HttpState {
    pub app: Arc<App>,
}

pub fn router(app: Arc<App>) -> Router {
    Router::new()
        .route("/health", get(health))
        .route("/ready", get(ready))
        .route("/me", get(me))
        .route("/provider/patients", get(provider_patients))
        .route("/surveys/{instrument_id}/assignments", post(assign))
        .route("/provider/assignments/{id}/cancel", post(cancel))
        .route("/provider/assignments/{id}/result", get(result))
        .route("/patient/assignments", get(patient_assignments))
        .route("/patient/assignments/{id}", get(patient_assignment))
        .route("/assignments/{id}/responses", post(submit))
        .route("/assignments/{id}/progress", post(progress))
        .route("/messages/threads", get(list_threads).post(create_thread))
        .route(
            "/messages/threads/{id}/messages",
            get(list_messages).post(reply),
        )
        .route("/admin/care-relationships", get(list_rels).post(create_rel))
        .route("/admin/care-relationships/{id}/end", post(end_rel))
        .route("/admin/instruments/{id}/versions", post(add_version))
        .route("/admin/audit/verify", get(verify_audit))
        .route("/provider/patients/{pid}/trends/{iid}", get(trends))
        .route("/provider/instruments", get(instruments))
        .route("/staff/alerts", get(alerts))
        .route("/staff/alerts/{id}/acknowledge", post(ack))
        .route("/patient/notices", get(notices))
        .route("/safety/minimums", get(minimums))
        .route("/admin/org-config", get(get_cfg).post(accept_cfg))
        .route("/admin/people", get(people))
        .route("/staff/ai/status", get(ai_status))
        .with_state(HttpState { app })
}

fn principal(state: &HttpState, headers: &HeaderMap) -> Result<Principal, ApiError> {
    let conn = state
        .app
        .conn
        .lock()
        .map_err(|_| ApiError::Internal("lock".into()))?;
    let authz = headers.get("authorization").and_then(|v| v.to_str().ok());
    let demo = headers.get("x-demo-user").and_then(|v| v.to_str().ok());
    auth::get_principal(&conn, &state.app.settings, authz, demo)
}

fn json_ok(value: Value, emergency: bool) -> Response {
    let mut resp = (StatusCode::OK, Json(value)).into_response();
    apply_headers(resp.headers_mut(), emergency);
    resp
}

fn apply_headers(headers: &mut axum::http::HeaderMap, emergency: bool) {
    headers.insert("x-content-type-options", "nosniff".parse().unwrap());
    headers.insert("x-frame-options", "DENY".parse().unwrap());
    headers.insert("referrer-policy", "no-referrer".parse().unwrap());
    headers.insert("cache-control", "no-store".parse().unwrap());
    if emergency {
        headers.insert("x-emergency-notice", EMERGENCY_NOTICE.parse().unwrap());
    }
}

async fn health(State(state): State<HttpState>) -> Response {
    json_ok(state.app.health(), false)
}

async fn ready(State(state): State<HttpState>) -> Result<Response, ApiError> {
    Ok(json_ok(state.app.ready()?, false))
}

async fn me(State(state): State<HttpState>, headers: HeaderMap) -> Result<Response, ApiError> {
    let p = principal(&state, &headers)?;
    Ok(json_ok(state.app.me(&p)?, false))
}

async fn provider_patients(
    State(state): State<HttpState>,
    headers: HeaderMap,
) -> Result<Response, ApiError> {
    let p = principal(&state, &headers)?;
    Ok(json_ok(state.app.provider_patients(&p)?, false))
}

async fn assign(
    State(state): State<HttpState>,
    headers: HeaderMap,
    Path(instrument_id): Path<String>,
    Json(payload): Json<Value>,
) -> Result<Response, ApiError> {
    let p = principal(&state, &headers)?;
    Ok(json_ok(
        state.app.assign(&p, &instrument_id, &payload)?,
        false,
    ))
}

async fn cancel(
    State(state): State<HttpState>,
    headers: HeaderMap,
    Path(id): Path<i64>,
) -> Result<Response, ApiError> {
    let p = principal(&state, &headers)?;
    Ok(json_ok(state.app.cancel_assignment(&p, id)?, false))
}

async fn result(
    State(state): State<HttpState>,
    headers: HeaderMap,
    Path(id): Path<i64>,
) -> Result<Response, ApiError> {
    let p = principal(&state, &headers)?;
    Ok(json_ok(state.app.get_result(&p, id)?, false))
}

#[derive(Deserialize)]
struct Page {
    limit: Option<i64>,
    offset: Option<i64>,
}

async fn patient_assignments(
    State(state): State<HttpState>,
    headers: HeaderMap,
    Query(page): Query<Page>,
) -> Result<Response, ApiError> {
    let p = principal(&state, &headers)?;
    Ok(json_ok(
        state
            .app
            .patient_assignments(&p, page.limit.unwrap_or(50), page.offset.unwrap_or(0))?,
        true,
    ))
}

async fn patient_assignment(
    State(state): State<HttpState>,
    headers: HeaderMap,
    Path(id): Path<i64>,
) -> Result<Response, ApiError> {
    let p = principal(&state, &headers)?;
    Ok(json_ok(state.app.patient_assignment_get(&p, id)?, true))
}

async fn submit(
    State(state): State<HttpState>,
    headers: HeaderMap,
    Path(id): Path<i64>,
    Json(payload): Json<Value>,
) -> Result<Response, ApiError> {
    let p = principal(&state, &headers)?;
    Ok(json_ok(state.app.submit_response(&p, id, &payload)?, true))
}

async fn progress(
    State(state): State<HttpState>,
    headers: HeaderMap,
    Path(id): Path<i64>,
    Json(payload): Json<Value>,
) -> Result<Response, ApiError> {
    let p = principal(&state, &headers)?;
    Ok(json_ok(state.app.save_progress(&p, id, &payload)?, true))
}

async fn create_thread(
    State(state): State<HttpState>,
    headers: HeaderMap,
    Json(payload): Json<Value>,
) -> Result<Response, ApiError> {
    let p = principal(&state, &headers)?;
    Ok(json_ok(state.app.create_thread(&p, &payload)?, true))
}

async fn list_threads(
    State(state): State<HttpState>,
    headers: HeaderMap,
) -> Result<Response, ApiError> {
    let p = principal(&state, &headers)?;
    Ok(json_ok(state.app.list_threads(&p)?, true))
}

async fn list_messages(
    State(state): State<HttpState>,
    headers: HeaderMap,
    Path(id): Path<i64>,
) -> Result<Response, ApiError> {
    let p = principal(&state, &headers)?;
    Ok(json_ok(state.app.list_messages(&p, id)?, true))
}

async fn reply(
    State(state): State<HttpState>,
    headers: HeaderMap,
    Path(id): Path<i64>,
    Json(payload): Json<Value>,
) -> Result<Response, ApiError> {
    let p = principal(&state, &headers)?;
    Ok(json_ok(state.app.reply(&p, id, &payload)?, true))
}

async fn create_rel(
    State(state): State<HttpState>,
    headers: HeaderMap,
    Json(payload): Json<Value>,
) -> Result<Response, ApiError> {
    let p = principal(&state, &headers)?;
    Ok(json_ok(state.app.create_relationship(&p, &payload)?, false))
}

async fn end_rel(
    State(state): State<HttpState>,
    headers: HeaderMap,
    Path(id): Path<i64>,
) -> Result<Response, ApiError> {
    let p = principal(&state, &headers)?;
    Ok(json_ok(state.app.end_relationship(&p, id)?, false))
}

async fn add_version(
    State(state): State<HttpState>,
    headers: HeaderMap,
    Path(id): Path<String>,
    Json(payload): Json<Value>,
) -> Result<Response, ApiError> {
    let p = principal(&state, &headers)?;
    Ok(json_ok(
        state.app.add_instrument_version(&p, &id, &payload)?,
        false,
    ))
}

async fn verify_audit(
    State(state): State<HttpState>,
    headers: HeaderMap,
) -> Result<Response, ApiError> {
    let p = principal(&state, &headers)?;
    Ok(json_ok(state.app.verify_audit(&p)?, false))
}

async fn trends(
    State(state): State<HttpState>,
    headers: HeaderMap,
    Path((pid, iid)): Path<(String, String)>,
) -> Result<Response, ApiError> {
    let p = principal(&state, &headers)?;
    Ok(json_ok(state.app.trends(&p, &pid, &iid)?, false))
}

async fn instruments(
    State(state): State<HttpState>,
    headers: HeaderMap,
) -> Result<Response, ApiError> {
    let p = principal(&state, &headers)?;
    Ok(json_ok(state.app.list_instruments(&p)?, false))
}

async fn alerts(State(state): State<HttpState>, headers: HeaderMap) -> Result<Response, ApiError> {
    let p = principal(&state, &headers)?;
    Ok(json_ok(state.app.staff_alerts(&p, false)?, false))
}

async fn ack(
    State(state): State<HttpState>,
    headers: HeaderMap,
    Path(id): Path<i64>,
) -> Result<Response, ApiError> {
    let p = principal(&state, &headers)?;
    Ok(json_ok(state.app.ack_alert(&p, id)?, false))
}

async fn notices(State(state): State<HttpState>, headers: HeaderMap) -> Result<Response, ApiError> {
    let p = principal(&state, &headers)?;
    Ok(json_ok(state.app.patient_notices(&p)?, true))
}

async fn minimums(
    State(state): State<HttpState>,
    headers: HeaderMap,
) -> Result<Response, ApiError> {
    let _p = principal(&state, &headers)?;
    Ok(json_ok(state.app.safety_minimums(), false))
}

async fn get_cfg(State(state): State<HttpState>, headers: HeaderMap) -> Result<Response, ApiError> {
    let p = principal(&state, &headers)?;
    Ok(json_ok(state.app.get_org_config(&p)?, false))
}

async fn accept_cfg(
    State(state): State<HttpState>,
    headers: HeaderMap,
    Json(payload): Json<Value>,
) -> Result<Response, ApiError> {
    let p = principal(&state, &headers)?;
    Ok(json_ok(state.app.accept_org_config(&p, &payload)?, false))
}

async fn people(State(state): State<HttpState>, headers: HeaderMap) -> Result<Response, ApiError> {
    let p = principal(&state, &headers)?;
    let conn = state
        .app
        .conn
        .lock()
        .map_err(|_| ApiError::Internal("lock".into()))?;
    state.app.require_cap_public(&conn, &p, "care.manage")?;
    let mut stmt = conn.prepare(
        "SELECT id, role FROM people WHERE organization_id = ?1 AND is_active = 1 AND role IN ('provider','nurse','patient') ORDER BY id",
    )?;
    let rows = stmt.query_map(rusqlite::params![p.organization_id], |r| {
        Ok(json!({"id": r.get::<_, String>(0)?, "role": r.get::<_, String>(1)?}))
    })?;
    Ok(json_ok(
        Value::Array(rows.filter_map(Result::ok).collect()),
        false,
    ))
}

async fn list_rels(
    State(state): State<HttpState>,
    headers: HeaderMap,
) -> Result<Response, ApiError> {
    let p = principal(&state, &headers)?;
    let conn = state
        .app
        .conn
        .lock()
        .map_err(|_| ApiError::Internal("lock".into()))?;
    state.app.require_cap_public(&conn, &p, "care.manage")?;
    let mut stmt = conn.prepare(
        "SELECT id, provider_id, patient_id, active, created_at, ended_at FROM care_relationships WHERE organization_id = ?1 AND active = 1 ORDER BY id",
    )?;
    let rows = stmt.query_map(rusqlite::params![p.organization_id], |r| {
        Ok(json!({
            "id": r.get::<_, i64>(0)?,
            "provider_id": r.get::<_, String>(1)?,
            "patient_id": r.get::<_, String>(2)?,
            "active": r.get::<_, i64>(3)? == 1,
            "created_at": r.get::<_, String>(4)?,
            "ended_at": r.get::<_, Option<String>>(5)?
        }))
    })?;
    Ok(json_ok(
        Value::Array(rows.filter_map(Result::ok).collect()),
        false,
    ))
}

async fn ai_status(
    State(state): State<HttpState>,
    headers: HeaderMap,
) -> Result<Response, ApiError> {
    let p = principal(&state, &headers)?;
    if p.role == "patient" {
        return Err(ApiError::forbidden("Insufficient role"));
    }
    let conn = state
        .app
        .conn
        .lock()
        .map_err(|_| ApiError::Internal("lock".into()))?;
    let settings = state.app.effective(&conn, &p.organization_id)?;
    Ok(json_ok(
        crate::ai::status_payload(&state.app.settings, &settings),
        false,
    ))
}

/// In-process request helper used by tests and the parity CLI. No sockets.
pub fn dispatch(
    app: &App,
    method: &str,
    path: &str,
    user: Option<&str>,
    body: Option<Value>,
) -> (u16, Value) {
    let headers_user = user.map(str::to_string);
    let run = || -> Result<Value, ApiError> {
        let principal = {
            let conn = app
                .conn
                .lock()
                .map_err(|_| ApiError::Internal("lock".into()))?;
            auth::get_principal(&conn, &app.settings, None, headers_user.as_deref())?
        };
        route(
            app,
            method,
            path,
            &principal,
            body.clone().unwrap_or(json!({})),
        )
    };
    if path == "/health" {
        return (200, app.health());
    }
    if path == "/ready" {
        return match app.ready() {
            Ok(v) => (200, v),
            Err(e) => (e.status(), e.body()),
        };
    }
    match run() {
        Ok(v) => (200, v),
        Err(e) => (e.status(), e.body()),
    }
}

fn route(
    app: &App,
    method: &str,
    path: &str,
    p: &Principal,
    body: Value,
) -> Result<Value, ApiError> {
    let parts: Vec<&str> = path.trim_matches('/').split('/').collect();
    match (method, parts.as_slice()) {
        ("GET", ["me"]) => app.me(p),
        ("GET", ["provider", "patients"]) => app.provider_patients(p),
        ("POST", ["surveys", iid, "assignments"]) => app.assign(p, iid, &body),
        ("POST", ["provider", "assignments", id, "cancel"]) => {
            app.cancel_assignment(p, parse_id(id)?)
        }
        ("GET", ["provider", "assignments", id, "result"]) => app.get_result(p, parse_id(id)?),
        ("GET", ["patient", "assignments"]) => app.patient_assignments(p, 50, 0),
        ("GET", ["patient", "assignments", id]) => app.patient_assignment_get(p, parse_id(id)?),
        ("POST", ["assignments", id, "responses"]) => app.submit_response(p, parse_id(id)?, &body),
        ("POST", ["assignments", id, "progress"]) => app.save_progress(p, parse_id(id)?, &body),
        ("POST", ["messages", "threads"]) => app.create_thread(p, &body),
        ("GET", ["messages", "threads"]) => app.list_threads(p),
        ("GET", ["messages", "threads", id, "messages"]) => app.list_messages(p, parse_id(id)?),
        ("POST", ["messages", "threads", id, "messages"]) => app.reply(p, parse_id(id)?, &body),
        ("POST", ["admin", "care-relationships"]) => app.create_relationship(p, &body),
        ("POST", ["admin", "care-relationships", id, "end"]) => {
            app.end_relationship(p, parse_id(id)?)
        }
        ("GET", ["admin", "care-relationships"]) => {
            let conn = app
                .conn
                .lock()
                .map_err(|_| ApiError::Internal("lock".into()))?;
            app.require_cap_public(&conn, p, "care.manage")?;
            let mut stmt = conn.prepare(
                "SELECT id, provider_id, patient_id, active, created_at, ended_at FROM care_relationships WHERE organization_id = ?1 AND active = 1 ORDER BY id",
            )?;
            let rows = stmt.query_map(rusqlite::params![p.organization_id], |r| {
                Ok(json!({
                    "id": r.get::<_, i64>(0)?,
                    "provider_id": r.get::<_, String>(1)?,
                    "patient_id": r.get::<_, String>(2)?,
                    "active": r.get::<_, i64>(3)? == 1,
                    "created_at": r.get::<_, String>(4)?,
                    "ended_at": r.get::<_, Option<String>>(5)?
                }))
            })?;
            Ok(Value::Array(rows.filter_map(Result::ok).collect()))
        }
        ("POST", ["admin", "instruments", iid, "versions"]) => {
            app.add_instrument_version(p, iid, &body)
        }
        ("GET", ["admin", "audit", "verify"]) => app.verify_audit(p),
        ("GET", ["provider", "patients", pid, "trends", iid]) => app.trends(p, pid, iid),
        ("GET", ["provider", "instruments"]) => app.list_instruments(p),
        ("GET", ["staff", "alerts"]) => app.staff_alerts(p, false),
        ("POST", ["staff", "alerts", id, "acknowledge"]) => app.ack_alert(p, parse_id(id)?),
        ("GET", ["patient", "notices"]) => app.patient_notices(p),
        ("GET", ["safety", "minimums"]) => Ok(app.safety_minimums()),
        ("GET", ["admin", "org-config"]) => app.get_org_config(p),
        ("POST", ["admin", "org-config"]) => app.accept_org_config(p, &body),
        ("GET", ["staff", "ai", "status"]) => {
            if p.role == "patient" {
                return Err(ApiError::forbidden("Insufficient role"));
            }
            let conn = app
                .conn
                .lock()
                .map_err(|_| ApiError::Internal("lock".into()))?;
            let settings = app.effective(&conn, &p.organization_id)?;
            Ok(crate::ai::status_payload(&app.settings, &settings))
        }
        _ => Err(ApiError::not_found("Not found")),
    }
}

fn parse_id(raw: &str) -> Result<i64, ApiError> {
    raw.parse()
        .map_err(|_| ApiError::unprocessable("invalid id"))
}

#[allow(dead_code)]
fn _bytes(_: Bytes) {}
