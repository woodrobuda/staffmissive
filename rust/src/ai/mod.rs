// Copyright 2026 Roy Woods
//! Optional advisory AI layer. Completely disabled by default.
//! Enabled only with `--features ai` AND `REPO_AI_ENABLED=1`. `REPO_AI_DISABLED=1` always wins.
//! AI never sends messages or mutates clinical state.
use crate::config::Settings;
use crate::orgconfig::OrgSettings;
use serde_json::{json, Value};

pub const ENABLE_VAR: &str = "REPO_AI_ENABLED";
pub const DISABLE_VAR: &str = "REPO_AI_DISABLED";
pub const EXIT_DISABLED: i32 = 3;
pub const AI_LABEL: &str = "AI-drafted — review before sending";
pub const SUMMARY_LABEL: &str =
    "AI-generated summary — for care team only; verify against the thread";

pub fn ai_enabled() -> bool {
    ai_enabled_from(
        std::env::var(DISABLE_VAR).ok().as_deref(),
        std::env::var(ENABLE_VAR).ok().as_deref(),
    )
}

pub fn ai_enabled_from(disabled: Option<&str>, enabled: Option<&str>) -> bool {
    let disable = disabled.unwrap_or("").trim().to_ascii_lowercase();
    if !matches!(disable.as_str(), "" | "0" | "false" | "no" | "off") {
        return false;
    }
    matches!(
        enabled.unwrap_or("").trim().to_ascii_lowercase().as_str(),
        "1" | "true" | "yes" | "on"
    )
}

pub fn disabled_message() -> String {
    format!(
        "AI access is disabled. Set {ENABLE_VAR}=1 (and leave {DISABLE_VAR} unset) to enable it; {DISABLE_VAR}=1 always keeps it off. Nothing was started and no model was contacted."
    )
}

pub fn status_payload(settings: &Settings, org: &OrgSettings) -> Value {
    let feature_on =
        cfg!(feature = "ai") && ai_enabled() && settings.ai_enabled && org.features.ai_staff_assist;
    json!({
        "ai_features": if feature_on { "enabled" } else { "disabled" },
        "deployment_enabled": settings.ai_enabled && cfg!(feature = "ai") && ai_enabled(),
        "org_enabled": org.features.ai_staff_assist,
        "provider": if feature_on { json!(settings.ai_provider) } else { Value::Null },
        "model": if feature_on { json!(settings.ai_model) } else { Value::Null },
        "endpoint_is_local": true,
        "staff_side_only": true,
        "include_sensitive_messages": org.ai_include_sensitive_messages,
        "patient_default": if org.patient_ai_opt_out_default { "opted_out" } else { "opted_in" },
        "label": AI_LABEL,
        "never": [
            "sends messages",
            "books or changes appointments",
            "joins video visits",
            "infers patient understanding",
            "produces pre-send warnings (those stay rule-based)",
            "drafts dosing instructions",
            "reads attachments"
        ]
    })
}

pub fn redact(text: &str) -> String {
    let mut out = text.to_string();
    let patterns = [
        (r"\b\d{3}-\d{2}-\d{4}\b", "[SSN]"),
        (r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "[EMAIL]"),
        (r"\b\d{3}[-. ]\d{3}[-. ]\d{4}\b", "[PHONE]"),
        (
            r"(?i)\b(bearer|basic)\s+[a-z0-9._~+/=-]{8,}",
            "Bearer [REDACTED]",
        ),
    ];
    for (pat, repl) in patterns {
        if let Ok(re) = regex::Regex::new(pat) {
            out = re.replace_all(&out, repl).into_owned();
        }
    }
    out
}

pub fn contains_dosing(text: &str) -> bool {
    regex::Regex::new(
        r"(?i)\b\d+(?:\.\d+)?\s*(?:mg|mcg|g|ml|units?|tablets?|capsules?)\b|\b(?:once|twice)\s+(?:a|per)\s+day\b",
    )
    .map(|re| re.is_match(text))
    .unwrap_or(false)
}

/// Deterministic mock used in tests/CI. Never contacts the network.
pub fn mock_complete(kind: &str, transcript: &[(String, String)]) -> String {
    let last = transcript.last().map(|(_, t)| t.as_str()).unwrap_or("");
    if kind == "summary" {
        format!(
            "What happened: {} message(s) in the authorized view. What is open: staff review. Who is waiting: care team follow-up. Last note length {}.",
            transcript.len(),
            last.len()
        )
    } else {
        "Thanks for your message. I will review this and follow up.".into()
    }
}

#[cfg(feature = "ai")]
pub mod runtime;
