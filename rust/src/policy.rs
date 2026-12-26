// Copyright 2026 Roy Woods
use crate::orgconfig::OrgSettings;
use std::collections::BTreeSet;

pub const CLINICAL_ROLES: &[&str] = &["provider", "nurse"];

pub fn role_capabilities(role: &str) -> BTreeSet<&'static str> {
    let caps: &[&str] = match role {
        "provider" => &[
            "patients.list",
            "results.read",
            "surveys.assign",
            "messages.read",
            "messages.send",
            "threads.create",
            "content.approve",
            "ai.assist",
        ],
        "nurse" => &[
            "patients.list",
            "results.read",
            "messages.read",
            "messages.send",
            "threads.create",
            "ai.assist",
        ],
        "front_desk" => &["appointments.manage", "contacts.read"],
        "admin" => &[
            "settings.manage",
            "audit.verify",
            "care.manage",
            "content.pin",
            "instruments.manage",
        ],
        _ => &[],
    };
    caps.iter().copied().collect()
}

pub fn capabilities(role: &str, settings: &OrgSettings) -> BTreeSet<String> {
    let mut caps: BTreeSet<String> = role_capabilities(role)
        .into_iter()
        .map(str::to_string)
        .collect();
    if let Some(removed) = settings.role_restrictions.get(role) {
        for cap in removed {
            caps.remove(cap);
        }
    }
    caps
}

pub fn has_cap(role: &str, settings: &OrgSettings, cap: &str) -> bool {
    capabilities(role, settings).contains(cap)
}
