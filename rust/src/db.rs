// Copyright 2026 Roy Woods
use crate::error::ApiError;
use rusqlite::Connection;

pub const SCHEMA: &str = r#"
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS people (
  id TEXT PRIMARY KEY,
  role TEXT NOT NULL,
  organization_id TEXT NOT NULL,
  oidc_issuer TEXT,
  oidc_subject TEXT,
  is_active INTEGER NOT NULL DEFAULT 1,
  care_status TEXT NOT NULL DEFAULT 'active',
  care_status_changed_at TEXT,
  research_opt_out INTEGER NOT NULL DEFAULT 0,
  ai_assist_allowed INTEGER
);
CREATE TABLE IF NOT EXISTS care_relationships (
  id INTEGER PRIMARY KEY,
  organization_id TEXT NOT NULL,
  provider_id TEXT NOT NULL,
  patient_id TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  ended_at TEXT,
  UNIQUE(provider_id, patient_id)
);
CREATE TABLE IF NOT EXISTS instruments (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  current_version INTEGER NOT NULL,
  active INTEGER NOT NULL DEFAULT 1,
  scoring TEXT
);
CREATE TABLE IF NOT EXISTS instrument_versions (
  id INTEGER PRIMARY KEY,
  instrument_id TEXT NOT NULL,
  version INTEGER NOT NULL,
  questions_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE(instrument_id, version)
);
CREATE TABLE IF NOT EXISTS assignments (
  id INTEGER PRIMARY KEY,
  organization_id TEXT NOT NULL,
  provider_id TEXT NOT NULL,
  patient_id TEXT NOT NULL,
  instrument_id TEXT NOT NULL,
  instrument_version INTEGER NOT NULL,
  idempotency_key TEXT NOT NULL,
  request_fingerprint TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'assigned',
  due_at TEXT,
  created_at TEXT NOT NULL,
  UNIQUE(provider_id, idempotency_key)
);
CREATE TABLE IF NOT EXISTS responses (
  id INTEGER PRIMARY KEY,
  assignment_id INTEGER NOT NULL UNIQUE,
  answers_ciphertext BLOB NOT NULL,
  answers_fingerprint TEXT NOT NULL,
  demo_score INTEGER NOT NULL,
  submitted_at TEXT NOT NULL,
  reviewed_by TEXT,
  reviewed_at TEXT
);
CREATE TABLE IF NOT EXISTS message_threads (
  id INTEGER PRIMARY KEY,
  organization_id TEXT NOT NULL,
  provider_id TEXT NOT NULL,
  patient_id TEXT NOT NULL,
  subject_ciphertext BLOB NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY,
  thread_id INTEGER NOT NULL,
  sender_id TEXT NOT NULL,
  body_ciphertext BLOB,
  redacted_at TEXT,
  sensitive INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS content_pins (
  id INTEGER PRIMARY KEY,
  organization_id TEXT NOT NULL,
  slug TEXT NOT NULL,
  revision INTEGER NOT NULL,
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  body_sha256 TEXT NOT NULL,
  pinned_by TEXT NOT NULL,
  pinned_at TEXT NOT NULL,
  approved_by TEXT,
  approved_at TEXT,
  recalled_at TEXT,
  UNIQUE(organization_id, slug)
);
CREATE TABLE IF NOT EXISTS content_pin_proposals (
  id INTEGER PRIMARY KEY,
  organization_id TEXT NOT NULL,
  slug TEXT NOT NULL,
  revision INTEGER NOT NULL,
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  body_sha256 TEXT NOT NULL,
  proposed_by TEXT NOT NULL,
  proposed_at TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  decided_by TEXT,
  decided_at TEXT
);
CREATE TABLE IF NOT EXISTS recall_sync_state (
  id INTEGER PRIMARY KEY,
  last_recalled_at TEXT
);
CREATE TABLE IF NOT EXISTS audit_events (
  id INTEGER PRIMARY KEY,
  organization_id TEXT NOT NULL,
  actor_id TEXT NOT NULL,
  action TEXT NOT NULL,
  resource_type TEXT NOT NULL,
  resource_id TEXT NOT NULL,
  outcome TEXT NOT NULL,
  created_at TEXT NOT NULL,
  prev_hash TEXT NOT NULL,
  hash TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS org_configurations (
  id INTEGER PRIMARY KEY,
  organization_id TEXT NOT NULL,
  version INTEGER NOT NULL,
  settings_json TEXT NOT NULL,
  settings_sha256 TEXT NOT NULL,
  accepted_by TEXT NOT NULL,
  accepted_by_name TEXT NOT NULL,
  accepted_by_title TEXT NOT NULL,
  accepted_at TEXT NOT NULL,
  UNIQUE(organization_id, version)
);
CREATE TABLE IF NOT EXISTS survey_progress (
  id INTEGER PRIMARY KEY,
  assignment_id INTEGER NOT NULL UNIQUE,
  answers_ciphertext BLOB NOT NULL,
  answered_count INTEGER NOT NULL,
  last_item TEXT,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS care_alerts (
  id INTEGER PRIMARY KEY,
  organization_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  priority TEXT NOT NULL DEFAULT 'normal',
  patient_id TEXT,
  recipient_id TEXT NOT NULL,
  ref TEXT NOT NULL,
  detail_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  acknowledged_by TEXT,
  acknowledged_at TEXT,
  UNIQUE(kind, ref, recipient_id)
);
CREATE TABLE IF NOT EXISTS reminders (
  id INTEGER PRIMARY KEY,
  organization_id TEXT NOT NULL,
  patient_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  ref TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued',
  created_at TEXT NOT NULL,
  UNIQUE(kind, ref)
);
CREATE TABLE IF NOT EXISTS patient_notices (
  id INTEGER PRIMARY KEY,
  organization_id TEXT NOT NULL,
  patient_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS break_glass_grants (
  id INTEGER PRIMARY KEY,
  organization_id TEXT NOT NULL,
  staff_id TEXT NOT NULL,
  patient_id TEXT NOT NULL,
  reason_ciphertext BLOB NOT NULL,
  granted_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  reviewed_by TEXT,
  reviewed_at TEXT,
  review_outcome TEXT
);
CREATE TABLE IF NOT EXISTS appointment_requests (
  id INTEGER PRIMARY KEY,
  organization_id TEXT NOT NULL,
  patient_id TEXT NOT NULL,
  preferred_window TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'open',
  created_at TEXT NOT NULL,
  handled_by TEXT,
  handled_at TEXT
);
CREATE TABLE IF NOT EXISTS feedback (
  id INTEGER PRIMARY KEY,
  organization_id TEXT NOT NULL,
  patient_id TEXT NOT NULL,
  body_ciphertext BLOB NOT NULL,
  harm_flag INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS home_readings (
  id INTEGER PRIMARY KEY,
  organization_id TEXT NOT NULL,
  patient_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  value_ciphertext BLOB NOT NULL,
  unit TEXT NOT NULL,
  measured_at TEXT NOT NULL,
  created_at TEXT NOT NULL,
  reviewed_by TEXT,
  reviewed_at TEXT
);
CREATE TABLE IF NOT EXISTS attachments (
  id INTEGER PRIMARY KEY,
  organization_id TEXT NOT NULL,
  thread_id INTEGER NOT NULL,
  uploaded_by TEXT NOT NULL,
  content_type TEXT NOT NULL,
  size_bytes INTEGER NOT NULL,
  sha256 TEXT NOT NULL,
  data_ciphertext BLOB NOT NULL,
  scan_result TEXT NOT NULL,
  created_at TEXT NOT NULL,
  reviewed_by TEXT,
  reviewed_at TEXT
);
CREATE TABLE IF NOT EXISTS content_assignments (
  id INTEGER PRIMARY KEY,
  organization_id TEXT NOT NULL,
  provider_id TEXT NOT NULL,
  patient_id TEXT NOT NULL,
  slug TEXT NOT NULL,
  revision INTEGER NOT NULL,
  created_at TEXT NOT NULL,
  first_opened_at TEXT,
  open_count INTEGER NOT NULL DEFAULT 0,
  max_scroll_pct INTEGER NOT NULL DEFAULT 0,
  seconds_open INTEGER NOT NULL DEFAULT 0,
  UNIQUE(patient_id, slug, revision)
);
"#;

pub fn open(url: &str) -> Result<Connection, ApiError> {
    let conn = if url == "sqlite::memory:" || url == "sqlite://" || url.contains(":memory:") {
        Connection::open_in_memory()
    } else if let Some(path) = url.strip_prefix("sqlite:///") {
        Connection::open(path)
    } else if url.starts_with("sqlite:") {
        Connection::open(url.trim_start_matches("sqlite:"))
    } else {
        Connection::open(url)
    }
    .map_err(|e| ApiError::Internal(e.to_string()))?;
    conn.execute_batch(SCHEMA)?;
    Ok(conn)
}
