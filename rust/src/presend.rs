// Copyright 2026 Roy Woods
use regex::Regex;
use rusqlite::Connection;
use serde_json::{json, Value};

const SENSITIVE_TERMS: &[&str] = &[
    "hiv",
    "std",
    "sti",
    "pregnan",
    "abortion",
    "contracept",
    "substance use",
    "opioid",
    "alcohol use",
    "methadone",
    "buprenorphine",
    "suicid",
    "self-harm",
    "depress",
    "psychiatr",
    "gender-affirming",
    "domestic violence",
    "sexual assault",
];

const HARM_TERMS: &[&str] = &[
    "hurt",
    "harm",
    "injur",
    "abuse",
    "unsafe",
    "neglect",
    "assault",
    "wrong medication",
    "wrong dose",
    "fell",
    "mistake",
    "error",
];

fn contains(text: &str, terms: &[&str]) -> Vec<String> {
    let low = text.to_lowercase();
    let mut found = Vec::new();
    for term in terms {
        let pattern = format!(r"\b{}", regex::escape(term));
        if Regex::new(&pattern)
            .map(|re| re.is_match(&low))
            .unwrap_or(false)
        {
            found.push((*term).to_string());
        }
    }
    found.sort();
    found.dedup();
    found
}

pub fn warnings(
    conn: &Connection,
    org: &str,
    thread_patient_id: &str,
    body: &str,
    labeled_sensitive: bool,
) -> Vec<Value> {
    let mut out = Vec::new();
    let mut stmt = conn
        .prepare(
            "SELECT id FROM people WHERE organization_id = ?1 AND role = 'patient' AND id != ?2",
        )
        .expect("prepare");
    let others: Vec<String> = stmt
        .query_map(rusqlite::params![org, thread_patient_id], |row| row.get(0))
        .expect("query")
        .filter_map(Result::ok)
        .collect();
    let low = body.to_lowercase();
    let mentioned = others.iter().any(|pid| {
        let pattern = format!(
            r"(^|[^\w-]){}([^\w-]|$)",
            regex::escape(&pid.to_lowercase())
        );
        Regex::new(&pattern)
            .map(|re| re.is_match(&low))
            .unwrap_or(false)
    });
    if mentioned {
        out.push(json!({
            "rule": "other_patient_reference",
            "message": "This message appears to mention another patient. Check before sending."
        }));
    }
    if !labeled_sensitive && !contains(body, SENSITIVE_TERMS).is_empty() {
        out.push(json!({
            "rule": "unlabeled_sensitive_content",
            "message": "This message may contain sensitive information but is not labeled sensitive. Proxies may be able to see unlabeled messages."
        }));
    }
    out
}

pub fn harm_flag(text: &str) -> bool {
    !contains(text, HARM_TERMS).is_empty()
}
