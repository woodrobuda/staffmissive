// Copyright 2026 Roy Woods
use crate::crypto::{canonical_json, sha256_hex};
use crate::error::ApiError;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::BTreeMap;

pub const EMERGENCY_NOTICE: &str = "Not for emergencies. If you are in danger or having a medical emergency, call 911. For a mental health crisis, call or text 988. Messages are not monitored for emergencies.";

pub fn locked_minimums() -> Value {
    json!({
        "crisis_handoff": "Crisis resources (988/911) are always shown on patient messaging surfaces and on self-harm survey answers.",
        "ai_self_identification": "Any automated/AI participant must identify itself as automated.",
        "clinician_approval_before_publishing": "Patient-facing content requires clinician approval before patients can see it.",
        "audit_logging": "Access to patient data and every configuration change are audit logged.",
        "no_ai_drafted_dosing": "Automated actors may never draft or send dosing instructions; delegated (AI) tokens cannot send messages.",
        "clinician_departure_reassignment": "A departing clinician's open work must be reassigned to a named colleague before access is removed, and affected patients receive a care-team-change notice.",
        "clinician_confirms_condition": "No automated principal can create a confirmed condition flag or move one to confirmed.",
        "no_automatic_disclosure": "Results and education for a pathway flag are released only by an authenticated clinician action.",
        "engagement_not_understanding": "Opening released material is observed access only and does not indicate understanding."
    })
}

const LOCKED_ALIASES: &[&str] = &[
    "crisis_handoff",
    "ai_self_identification",
    "clinician_approval_before_publishing",
    "audit_logging",
    "no_ai_drafted_dosing",
    "clinician_departure_reassignment",
    "crisis_banner",
    "emergency_banner",
    "audit",
    "audit_enabled",
    "ai_dosing",
    "dosing",
    "skip_reassignment",
    "require_clinician_approval",
    "clinician_confirms_condition",
    "no_automatic_disclosure",
    "engagement_not_understanding",
    "auto_confirm",
    "auto_release",
];

#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct Features {
    #[serde(default)]
    pub break_glass: bool,
    #[serde(default)]
    pub patient_attachments: bool,
    #[serde(default)]
    pub feedback_channel: bool,
    #[serde(default)]
    pub research_export: bool,
    #[serde(default)]
    pub social_needs_screening: bool,
    #[serde(default)]
    pub care_plan_reminders: bool,
    #[serde(default)]
    pub video_visits: bool,
    #[serde(default)]
    pub machine_translation: bool,
    #[serde(default)]
    pub home_readings: bool,
    #[serde(default)]
    pub patient_trend_view: bool,
    #[serde(default)]
    pub ai_staff_assist: bool,
    #[serde(default)]
    pub condition_pathway: bool,
}

impl Features {
    pub fn enabled(&self, name: &str) -> bool {
        match name {
            "break_glass" => self.break_glass,
            "patient_attachments" => self.patient_attachments,
            "feedback_channel" => self.feedback_channel,
            "research_export" => self.research_export,
            "care_plan_reminders" => self.care_plan_reminders,
            "video_visits" => self.video_visits,
            "home_readings" => self.home_readings,
            "ai_staff_assist" => self.ai_staff_assist,
            "condition_pathway" => self.condition_pathway,
            _ => false,
        }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct OrgSettings {
    #[serde(default)]
    pub features: Features,
    #[serde(default = "default_appointments")]
    pub appointments_mode: String,
    #[serde(default)]
    pub scheduling_url: Option<String>,
    #[serde(default)]
    pub video_visit_url: Option<String>,
    #[serde(default)]
    pub safety_contact_id: Option<String>,
    #[serde(default)]
    pub privacy_officer_id: Option<String>,
    #[serde(default)]
    pub patient_experience_contact_id: Option<String>,
    #[serde(default)]
    pub clinical_safety_reviewer_id: Option<String>,
    #[serde(default = "default_bg_minutes")]
    pub break_glass_max_minutes: i64,
    #[serde(default = "default_attach")]
    pub attachment_max_bytes: i64,
    #[serde(default = "default_unreviewed")]
    pub unreviewed_alert_hours: i64,
    #[serde(default = "default_incomplete")]
    pub incomplete_survey_flag_threshold: i64,
    #[serde(default = "default_review_months")]
    pub content_review_months: i64,
    #[serde(default = "default_retention")]
    pub record_retention_years: i64,
    #[serde(default = "default_teen")]
    pub teen_proxy_visibility: String,
    #[serde(default = "default_true")]
    pub ai_disclosure_labels: bool,
    #[serde(default = "default_true")]
    pub patient_ai_opt_out_default: bool,
    #[serde(default)]
    pub ai_include_sensitive_messages: bool,
    #[serde(default)]
    pub role_restrictions: BTreeMap<String, Vec<String>>,
}

fn default_appointments() -> String {
    "none".into()
}
fn default_bg_minutes() -> i64 {
    60
}
fn default_attach() -> i64 {
    5 * 1024 * 1024
}
fn default_unreviewed() -> i64 {
    72
}
fn default_incomplete() -> i64 {
    2
}
fn default_review_months() -> i64 {
    12
}
fn default_retention() -> i64 {
    6
}
fn default_teen() -> String {
    "strict".into()
}
fn default_true() -> bool {
    true
}

impl Default for OrgSettings {
    fn default() -> Self {
        Self {
            features: Features::default(),
            appointments_mode: default_appointments(),
            scheduling_url: None,
            video_visit_url: None,
            safety_contact_id: None,
            privacy_officer_id: None,
            patient_experience_contact_id: None,
            clinical_safety_reviewer_id: None,
            break_glass_max_minutes: default_bg_minutes(),
            attachment_max_bytes: default_attach(),
            unreviewed_alert_hours: default_unreviewed(),
            incomplete_survey_flag_threshold: default_incomplete(),
            content_review_months: default_review_months(),
            record_retention_years: default_retention(),
            teen_proxy_visibility: default_teen(),
            ai_disclosure_labels: true,
            patient_ai_opt_out_default: true,
            ai_include_sensitive_messages: false,
            role_restrictions: BTreeMap::new(),
        }
    }
}

impl OrgSettings {
    pub fn parse(value: &Value) -> Result<Self, ApiError> {
        if let Some(obj) = value.as_object() {
            let mut hit: Vec<String> = obj
                .keys()
                .filter(|k| LOCKED_ALIASES.contains(&k.as_str()))
                .cloned()
                .collect();
            if let Some(feats) = obj.get("features").and_then(Value::as_object) {
                hit.extend(
                    feats
                        .keys()
                        .filter(|k| LOCKED_ALIASES.contains(&k.as_str()))
                        .cloned(),
                );
            }
            if !hit.is_empty() {
                hit.sort();
                return Err(ApiError::unprocessable(format!(
                    "Locked safety minimums cannot be configured: {}",
                    hit.join(", ")
                )));
            }
        }
        let settings: OrgSettings = serde_json::from_value(value.clone())
            .map_err(|e| ApiError::unprocessable(e.to_string()))?;
        settings.validate()?;
        Ok(settings)
    }

    pub fn validate(&self) -> Result<(), ApiError> {
        if self.appointments_mode == "scheduling_link" && self.scheduling_url.is_none() {
            return Err(ApiError::unprocessable(
                "appointments_mode=scheduling_link requires scheduling_url",
            ));
        }
        if self.features.video_visits && self.video_visit_url.is_none() {
            return Err(ApiError::unprocessable(
                "video_visits requires video_visit_url",
            ));
        }
        if (self.features.break_glass || self.features.research_export)
            && self.privacy_officer_id.is_none()
        {
            return Err(ApiError::unprocessable(
                "break_glass and research_export require privacy_officer_id",
            ));
        }
        if self.features.feedback_channel && self.patient_experience_contact_id.is_none() {
            return Err(ApiError::unprocessable(
                "feedback_channel requires patient_experience_contact_id",
            ));
        }
        Ok(())
    }

    pub fn canonical(&self) -> String {
        canonical_json(&serde_json::to_value(self).unwrap_or(Value::Null))
    }

    pub fn sha256(&self) -> String {
        sha256_hex(self.canonical().as_bytes())
    }

    pub fn to_value(&self) -> Value {
        serde_json::to_value(self).unwrap_or(Value::Null)
    }
}
