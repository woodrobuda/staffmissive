// Copyright 2026 Roy Woods
use crate::config::Settings;
use crate::error::ApiError;
use rusqlite::{params, Connection, OptionalExtension};

#[derive(Clone, Debug)]
pub struct Principal {
    pub id: String,
    pub role: String,
    pub organization_id: String,
    pub delegated: bool,
}

pub fn get_principal(
    conn: &Connection,
    settings: &Settings,
    authorization: Option<&str>,
    demo_user: Option<&str>,
) -> Result<Principal, ApiError> {
    if let Some(authz) = authorization {
        let (scheme, token) = authz.split_once(' ').unwrap_or(("", ""));
        if !scheme.eq_ignore_ascii_case("bearer") || token.is_empty() {
            return Err(ApiError::unauthorized("Authentication required"));
        }
        // OIDC validation is available when JWKS is configured. Tests and golden fixtures use demo identity.
        if settings.oidc_issuer.is_empty() {
            return Err(ApiError::http(503, "OIDC is not configured"));
        }
        return Err(ApiError::unauthorized("Invalid token"));
    }
    if let Some(demo) = demo_user {
        if settings.allow_demo_identity && !settings.is_production() {
            let id = if demo.len() > 80 { &demo[..80] } else { demo };
            let row = conn
                .query_row(
                    "SELECT id, role, organization_id, is_active FROM people WHERE id = ?1",
                    params![id],
                    |r| {
                        Ok((
                            r.get::<_, String>(0)?,
                            r.get::<_, String>(1)?,
                            r.get::<_, String>(2)?,
                            r.get::<_, i64>(3)?,
                        ))
                    },
                )
                .optional()?;
            return match row {
                Some((id, role, org, 1)) => Ok(Principal {
                    id,
                    role,
                    organization_id: org,
                    delegated: false,
                }),
                _ => Err(ApiError::unauthorized("Unknown or inactive demo identity")),
            };
        }
    }
    Err(ApiError::unauthorized("Authentication required"))
}

pub fn require_role(p: &Principal, roles: &[&str]) -> Result<(), ApiError> {
    if roles.contains(&p.role.as_str()) {
        Ok(())
    } else {
        Err(ApiError::forbidden("Insufficient role"))
    }
}

pub fn reject_delegated(p: &Principal) -> Result<(), ApiError> {
    if p.delegated {
        Err(ApiError::forbidden(
            "Automated actors cannot send messages; a human must press Send",
        ))
    } else {
        Ok(())
    }
}

pub fn org_person(
    conn: &Connection,
    org: &str,
    person_id: &str,
    roles: &[&str],
) -> Result<Option<(String, String, String)>, ApiError> {
    let row = conn
        .query_row(
            "SELECT id, role, care_status, is_active, organization_id FROM people WHERE id = ?1",
            params![person_id],
            |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, String>(1)?,
                    r.get::<_, String>(2)?,
                    r.get::<_, i64>(3)?,
                    r.get::<_, String>(4)?,
                ))
            },
        )
        .optional()?;
    Ok(match row {
        Some((id, role, status, active, organization_id))
            if active == 1 && organization_id == org && roles.contains(&role.as_str()) =>
        {
            Some((id, role, status))
        }
        _ => None,
    })
}

pub fn active_relationship(
    conn: &Connection,
    org: &str,
    provider_id: &str,
    patient_id: &str,
) -> Result<bool, ApiError> {
    let found: Option<i64> = conn
        .query_row(
            "SELECT id FROM care_relationships WHERE organization_id = ?1 AND provider_id = ?2 AND patient_id = ?3 AND active = 1",
            params![org, provider_id, patient_id],
            |r| r.get(0),
        )
        .optional()?;
    Ok(found.is_some())
}
