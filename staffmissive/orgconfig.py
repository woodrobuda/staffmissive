"""Per-organization configuration with strictest defaults and non-negotiable safety minimums.

Every optional feature defaults to OFF. An org turns features on by accepting a new configuration
version; each version is stored immutably with the accepting officer and an audit event.

The locked safety minimums below are *not* settings. They are enforced in code paths regardless of any
configuration, and a configuration payload that tries to mention them is rejected outright.
"""

from __future__ import annotations

import hashlib
import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import OrgConfiguration

EMERGENCY_NOTICE = (
    "Not for emergencies. If you are in danger or having a medical emergency, call 911. "
    "For a mental health crisis, call or text 988. Messages are not monitored for emergencies."
)

# Locked minimums: enforced by code, never configurable. Keys are stable identifiers used in docs/tests.
LOCKED_MINIMUMS: dict[str, str] = {
    "crisis_handoff": "Crisis resources (988/911) are always shown on patient messaging surfaces and on "
    "self-harm survey answers.",
    "ai_self_identification": "Any automated/AI participant must identify itself as automated.",
    "clinician_approval_before_publishing": "Patient-facing content requires clinician approval before "
    "patients can see it.",
    "audit_logging": "Access to patient data and every configuration change are audit logged.",
    "no_ai_drafted_dosing": "Automated actors may never draft or send dosing instructions; delegated (AI) "
    "tokens cannot send messages.",
    "clinician_departure_reassignment": "A departing clinician's open work must be reassigned to a named "
    "colleague before access is removed, and affected patients receive a care-team-change notice.",
    "clinician_confirms_condition": "No automated principal can create a confirmed condition flag or move "
    "one to confirmed.",
    "no_automatic_disclosure": "Results and education for a pathway flag are released only by an authenticated "
    "clinician action.",
    "engagement_not_understanding": "Opening released material is observed access only and does not indicate "
    "understanding.",
}

_LOCKED_ALIASES = {
    *LOCKED_MINIMUMS,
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
}

PersonId = Annotated[str, StringConstraints(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9._:-]+$")]
HttpsUrl = Annotated[str, StringConstraints(max_length=500, pattern=r"^https://[^\s]+$")]

STAFF_ROLES = ("provider", "nurse", "front_desk", "admin")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Features(_Strict):
    """Optional features. All OFF until the org explicitly enables them."""

    break_glass: bool = False
    patient_attachments: bool = False
    feedback_channel: bool = False
    research_export: bool = False
    social_needs_screening: bool = False
    care_plan_reminders: bool = False
    video_visits: bool = False
    machine_translation: bool = False
    home_readings: bool = False
    patient_trend_view: bool = False
    # Staff-side AI assistance (reply suggestions, thread summaries). Also requires STAFFMISSIVE_AI_ENABLED.
    ai_staff_assist: bool = False
    # Synthetic condition-pathway demonstration (Python reference only). Off until the org enables it.
    condition_pathway: bool = False


class OrgSettings(_Strict):
    features: Features = Features()

    # Appointments: one of none (default) / callback request to front desk / link to org scheduling.
    appointments_mode: Literal["none", "callback", "scheduling_link"] = "none"
    scheduling_url: HttpsUrl | None = None
    video_visit_url: HttpsUrl | None = None

    # Named contacts. None means "not assigned"; features that need a contact refuse to run without one.
    safety_contact_id: PersonId | None = None  # receives self-harm survey alerts (falls back to clinician)
    privacy_officer_id: PersonId | None = None  # reviews break-glass use
    patient_experience_contact_id: PersonId | None = None  # receives the feedback channel
    clinical_safety_reviewer_id: PersonId | None = None

    # Tunables (strict defaults).
    break_glass_max_minutes: int = Field(default=60, ge=5, le=24 * 60)
    attachment_max_bytes: int = Field(default=5 * 1024 * 1024, ge=1024, le=20 * 1024 * 1024)
    unreviewed_alert_hours: int = Field(default=72, ge=1, le=24 * 30)
    incomplete_survey_flag_threshold: int = Field(default=2, ge=1, le=10)
    content_review_months: int = Field(default=12, ge=1, le=60)
    record_retention_years: int = Field(default=6, ge=6, le=30)
    teen_proxy_visibility: Literal["strict", "org_policy"] = "strict"
    ai_disclosure_labels: bool = True
    patient_ai_opt_out_default: bool = True
    # Whether AI staff assistance may read messages labelled sensitive. Default: never.
    ai_include_sensitive_messages: bool = False

    # Least-privilege role adjustments: an org may only REMOVE capabilities from a staff role.
    role_restrictions: dict[Literal["provider", "nurse", "front_desk", "admin"], list[str]] = Field(
        default_factory=dict
    )

    @model_validator(mode="before")
    @classmethod
    def _reject_locked(cls, data: object) -> object:
        if isinstance(data, dict):
            hit = sorted(k for k in data if k in _LOCKED_ALIASES)
            feats = data.get("features")
            if isinstance(feats, dict):
                hit += sorted(k for k in feats if k in _LOCKED_ALIASES)
            if hit:
                raise ValueError(f"Locked safety minimums cannot be configured: {', '.join(hit)}")
        return data

    @model_validator(mode="after")
    def _consistency(self) -> OrgSettings:
        if self.appointments_mode == "scheduling_link" and not self.scheduling_url:
            raise ValueError("appointments_mode=scheduling_link requires scheduling_url")
        if self.features.video_visits and not self.video_visit_url:
            raise ValueError("video_visits requires video_visit_url")
        if (self.features.break_glass or self.features.research_export) and not self.privacy_officer_id:
            raise ValueError("break_glass and research_export require privacy_officer_id")
        if self.features.feedback_channel and not self.patient_experience_contact_id:
            raise ValueError("feedback_channel requires patient_experience_contact_id")
        return self

    def canonical(self) -> str:
        return json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))


DEFAULT_SETTINGS = OrgSettings()


def current(db: Session, org: str) -> OrgConfiguration | None:
    return db.scalars(
        select(OrgConfiguration)
        .where(OrgConfiguration.organization_id == org)
        .order_by(OrgConfiguration.version.desc())
        .limit(1)
    ).first()


def effective(db: Session, org: str) -> OrgSettings:
    """Strictest defaults until the org has accepted a configuration."""
    row = current(db, org)
    if row is None:
        return DEFAULT_SETTINGS
    return OrgSettings.model_validate_json(row.settings_json)


def settings_sha256(settings: OrgSettings) -> str:
    return hashlib.sha256(settings.canonical().encode()).hexdigest()
