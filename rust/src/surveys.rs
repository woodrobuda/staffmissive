// Copyright 2026 Roy Woods
//! Scoring profiles keep item keys and numeric ranges only. Item wording is org-supplied
//! and is never stored in this port or in fixtures.
use serde_json::{json, Value};

#[derive(Clone, Copy)]
pub struct Profile {
    pub name: &'static str,
    pub items: &'static [&'static str],
    pub min_value: i64,
    pub max_value: i64,
    pub bands: &'static [(i64, i64, &'static str)],
    pub mid: i64,
    pub self_harm_item: Option<&'static str>,
}

const PHQ9_ITEMS: &[&str] = &["q1", "q2", "q3", "q4", "q5", "q6", "q7", "q8", "q9"];
const GAD7_ITEMS: &[&str] = &["q1", "q2", "q3", "q4", "q5", "q6", "q7"];

pub const PHQ9: Profile = Profile {
    name: "PHQ-9",
    items: PHQ9_ITEMS,
    min_value: 0,
    max_value: 3,
    bands: &[
        (0, 4, "minimal"),
        (5, 9, "mild"),
        (10, 14, "moderate"),
        (15, 19, "moderately severe"),
        (20, 27, "severe"),
    ],
    mid: 5,
    self_harm_item: Some("q9"),
};

pub const GAD7: Profile = Profile {
    name: "GAD-7",
    items: GAD7_ITEMS,
    min_value: 0,
    max_value: 3,
    bands: &[
        (0, 4, "minimal"),
        (5, 9, "mild"),
        (10, 14, "moderate"),
        (15, 21, "severe"),
    ],
    mid: 4,
    self_harm_item: None,
};

pub const TREND_LABEL: &str =
    "Not a diagnosis. Published severity bands shown for clinician reference only.";

pub fn profile(scoring: Option<&str>) -> Option<Profile> {
    match scoring {
        Some("phq9") => Some(PHQ9),
        Some("gad7") => Some(GAD7),
        _ => None,
    }
}

pub fn band(profile: Profile, score: i64) -> &'static str {
    for (lo, hi, label) in profile.bands {
        if *lo <= score && score <= *hi {
            return label;
        }
    }
    "out of range"
}

pub fn self_harm_positive(
    profile: Option<Profile>,
    answers: &serde_json::Map<String, Value>,
) -> bool {
    let Some(profile) = profile else {
        return false;
    };
    let Some(item) = profile.self_harm_item else {
        return false;
    };
    answers.get(item).and_then(Value::as_i64).unwrap_or(0) > 0
}

pub fn crisis_response() -> Value {
    json!({
        "show": true,
        "message": "If you are thinking about hurting yourself, call or text 988 now (Suicide & Crisis Lifeline). If you are in immediate danger, call 911.",
        "resources": [
            {"name": "988 Suicide & Crisis Lifeline", "contact": "988"},
            {"name": "Emergency", "contact": "911"}
        ],
        "care_team_notified": true
    })
}

pub fn validate_question_keys(profile: Profile, keys: &[String]) -> bool {
    if keys.len() != profile.items.len() {
        return false;
    }
    profile
        .items
        .iter()
        .all(|item| keys.iter().any(|k| k == item))
}
