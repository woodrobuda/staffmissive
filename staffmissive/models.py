from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, UTCDateTime, utcnow

ROLES = ("provider", "nurse", "front_desk", "patient", "admin")


class Person(Base):
    __tablename__ = "people"
    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    organization_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    oidc_issuer: Mapped[str | None] = mapped_column(String(255))
    oidc_subject: Mapped[str | None] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Patients only: active / discharged / deceased. Non-active stops prompts and blocks outbound messages.
    care_status: Mapped[str] = mapped_column(String(20), default="active", server_default="active", nullable=False)
    care_status_changed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # Patient opt-out from de-identified research export (honored even when the org enables export).
    research_opt_out: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    # Patient choice about staff-side AI assistance on their messages. None = org default
    # (`patient_ai_opt_out_default`, true unless the org changes it, meaning AI is NOT used).
    ai_assist_allowed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    __table_args__ = (
        UniqueConstraint("oidc_issuer", "oidc_subject", name="uq_people_oidc"),
        CheckConstraint("care_status in ('active','discharged','deceased')", name="ck_people_care_status"),
        CheckConstraint("role in ('provider','nurse','front_desk','patient','admin')", name="ck_people_role"),
    )


class CareRelationship(Base):
    __tablename__ = "care_relationships"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    provider_id: Mapped[str] = mapped_column(ForeignKey("people.id"), nullable=False)
    patient_id: Mapped[str] = mapped_column(ForeignKey("people.id"), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    __table_args__ = (UniqueConstraint("provider_id", "patient_id", name="uq_care_pair"),)


class Instrument(Base):
    __tablename__ = "instruments"
    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    current_version: Mapped[int] = mapped_column(Integer, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Validated instrument scoring profile (e.g. "phq9", "gad7"); None = generic sum, no bands.
    scoring: Mapped[str | None] = mapped_column(String(20))


class InstrumentVersion(Base):
    """Immutable question set. Assignments pin (instrument_id, version)."""

    __tablename__ = "instrument_versions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    instrument_id: Mapped[str] = mapped_column(ForeignKey("instruments.id"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    questions_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    __table_args__ = (UniqueConstraint("instrument_id", "version", name="uq_instrument_version"),)


class Assignment(Base):
    __tablename__ = "assignments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    provider_id: Mapped[str] = mapped_column(ForeignKey("people.id"), nullable=False)
    patient_id: Mapped[str] = mapped_column(ForeignKey("people.id"), nullable=False, index=True)
    instrument_id: Mapped[str] = mapped_column(ForeignKey("instruments.id"), nullable=False)
    instrument_version: Mapped[int] = mapped_column(Integer, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(120), nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="assigned", nullable=False)
    due_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    __table_args__ = (
        UniqueConstraint("provider_id", "idempotency_key", name="uq_assignment_idem"),
        CheckConstraint("status in ('assigned','completed','cancelled')", name="ck_assignment_status"),
    )


class Response(Base):
    __tablename__ = "responses"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    assignment_id: Mapped[int] = mapped_column(ForeignKey("assignments.id"), unique=True, nullable=False)
    answers_ciphertext: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    answers_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    demo_score: Mapped[int] = mapped_column(Integer, nullable=False)
    submitted_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    # Patient-reported data stays "not reviewed" until a clinician opens it.
    reviewed_by: Mapped[str | None] = mapped_column(String(80))
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class MessageThread(Base):
    __tablename__ = "message_threads"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    provider_id: Mapped[str] = mapped_column(ForeignKey("people.id"), nullable=False)
    patient_id: Mapped[str] = mapped_column(ForeignKey("people.id"), nullable=False)
    subject_ciphertext: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)


class Message(Base):
    __tablename__ = "messages"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    thread_id: Mapped[int] = mapped_column(ForeignKey("message_threads.id"), nullable=False, index=True)
    sender_id: Mapped[str] = mapped_column(ForeignKey("people.id"), nullable=False)
    body_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary)
    redacted_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # Sensitivity label (drives proxy visibility once proxy access exists).
    sensitive: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)


class ContentPin(Base):
    """Snapshot of a guidopress-published item pinned at an exact revision."""

    __tablename__ = "content_pins"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    slug: Mapped[str] = mapped_column(String(120), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    body_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    pinned_by: Mapped[str] = mapped_column(String(80), nullable=False)
    pinned_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    # Clinician who approved this version for patients (locked minimum: required before patients see it).
    approved_by: Mapped[str | None] = mapped_column(String(80))
    approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # Set when guidopress issues a safety recall for this revision; hides it from patients immediately.
    recalled_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    __table_args__ = (UniqueConstraint("organization_id", "slug", name="uq_pin_org_slug"),)


class ContentPinProposal(Base):
    """A fetched guidopress revision awaiting clinician approval. Patients keep the current pin meanwhile."""

    __tablename__ = "content_pin_proposals"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    slug: Mapped[str] = mapped_column(String(120), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    body_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    proposed_by: Mapped[str] = mapped_column(String(80), nullable=False)
    proposed_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    decided_by: Mapped[str | None] = mapped_column(String(80))
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    __table_args__ = (
        CheckConstraint("status in ('pending','approved','rejected','recalled')", name="ck_pin_proposal_status"),
    )


class RecallSyncState(Base):
    """Cursor for the guidopress recall feed."""

    __tablename__ = "recall_sync_state"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    last_recalled_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class AuditEvent(Base):
    """Append-only, hash-chained audit record. Never stores PHI or free text."""

    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(80), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(80), nullable=False)
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(80), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(120), nullable=False)
    outcome: Mapped[str] = mapped_column(String(30), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    prev_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    __table_args__ = (Index("ix_audit_org_created", "organization_id", "created_at"),)


class OrgConfiguration(Base):
    """Immutable, versioned org configuration record accepted by a named org officer."""

    __tablename__ = "org_configurations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    settings_json: Mapped[str] = mapped_column(Text, nullable=False)
    settings_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    accepted_by: Mapped[str] = mapped_column(ForeignKey("people.id"), nullable=False)
    accepted_by_name: Mapped[str] = mapped_column(String(200), nullable=False)
    accepted_by_title: Mapped[str] = mapped_column(String(200), nullable=False)
    accepted_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    __table_args__ = (UniqueConstraint("organization_id", "version", name="uq_org_config_version"),)


class SurveyProgress(Base):
    """Partially completed survey answers (encrypted), saved as the patient goes."""

    __tablename__ = "survey_progress"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    assignment_id: Mapped[int] = mapped_column(ForeignKey("assignments.id"), unique=True, nullable=False)
    answers_ciphertext: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    answered_count: Mapped[int] = mapped_column(Integer, nullable=False)
    last_item: Mapped[str | None] = mapped_column(String(40))
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)


class CareAlert(Base):
    """Staff work item. Structured fields only; never patient free text."""

    __tablename__ = "care_alerts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    priority: Mapped[str] = mapped_column(String(10), nullable=False, default="normal")
    patient_id: Mapped[str | None] = mapped_column(ForeignKey("people.id"))
    recipient_id: Mapped[str] = mapped_column(ForeignKey("people.id"), nullable=False, index=True)
    ref: Mapped[str] = mapped_column(String(120), nullable=False)
    detail_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    acknowledged_by: Mapped[str | None] = mapped_column(String(80))
    acknowledged_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    __table_args__ = (
        UniqueConstraint("kind", "ref", "recipient_id", name="uq_care_alert_ref"),
        CheckConstraint("priority in ('normal','high','urgent')", name="ck_care_alert_priority"),
    )


class Reminder(Base):
    """PHI-free reminder queued for delivery by an external notifier. At most one per assignment."""

    __tablename__ = "reminders"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(80), nullable=False)
    patient_id: Mapped[str] = mapped_column(ForeignKey("people.id"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    ref: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    __table_args__ = (
        UniqueConstraint("kind", "ref", name="uq_reminder_ref"),
        CheckConstraint("status in ('queued','sent','cancelled')", name="ck_reminder_status"),
    )


class PatientNotice(Base):
    """Generic, template-based notice shown to a patient (e.g. care-team change). No free text."""

    __tablename__ = "patient_notices"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(80), nullable=False)
    patient_id: Mapped[str] = mapped_column(ForeignKey("people.id"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)


class BreakGlassGrant(Base):
    """Time-limited emergency access with a stated reason; reviewed afterwards by the privacy officer."""

    __tablename__ = "break_glass_grants"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    staff_id: Mapped[str] = mapped_column(ForeignKey("people.id"), nullable=False)
    patient_id: Mapped[str] = mapped_column(ForeignKey("people.id"), nullable=False)
    reason_ciphertext: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    granted_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    reviewed_by: Mapped[str | None] = mapped_column(String(80))
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    review_outcome: Mapped[str | None] = mapped_column(String(20))


class AppointmentRequest(Base):
    """Callback request for the front desk. Nothing is ever booked automatically."""

    __tablename__ = "appointment_requests"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("people.id"), nullable=False)
    preferred_window: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    handled_by: Mapped[str | None] = mapped_column(String(80))
    handled_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class Feedback(Base):
    """Patient-experience feedback; separate from clinical messages."""

    __tablename__ = "feedback"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("people.id"), nullable=False)
    body_ciphertext: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    harm_flag: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)


class HomeReading(Base):
    """Patient-sent home device reading. Stored as patient-reported; no thresholds or alerts on values."""

    __tablename__ = "home_readings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("people.id"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    value_ciphertext: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    unit: Mapped[str] = mapped_column(String(20), nullable=False)
    measured_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    reviewed_by: Mapped[str | None] = mapped_column(String(80))
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class Attachment(Base):
    """Patient-submitted file. Metadata stripped, scanned, encrypted; never sent to automated analysis."""

    __tablename__ = "attachments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    thread_id: Mapped[int] = mapped_column(ForeignKey("message_threads.id"), nullable=False, index=True)
    uploaded_by: Mapped[str] = mapped_column(ForeignKey("people.id"), nullable=False)
    content_type: Mapped[str] = mapped_column(String(40), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    data_ciphertext: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    scan_result: Mapped[str] = mapped_column(String(20), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    reviewed_by: Mapped[str | None] = mapped_column(String(80))
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class ContentAssignment(Base):
    """Pinned content assigned to a patient, with observed reading behavior only."""

    __tablename__ = "content_assignments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    provider_id: Mapped[str] = mapped_column(ForeignKey("people.id"), nullable=False)
    patient_id: Mapped[str] = mapped_column(ForeignKey("people.id"), nullable=False, index=True)
    slug: Mapped[str] = mapped_column(String(120), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    first_opened_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    open_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_scroll_pct: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    seconds_open: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    __table_args__ = (UniqueConstraint("patient_id", "slug", "revision", name="uq_content_assignment"),)


class ProtocolDefinition(Base):
    """Immutable, versioned pathway protocol loaded from YAML. Synthetic demonstration only."""

    __tablename__ = "protocol_definitions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    key: Mapped[str] = mapped_column(String(80), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    definition_yaml: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    __table_args__ = (UniqueConstraint("organization_id", "key", "version", name="uq_protocol_org_key_version"),)


class Observation(Base):
    """Synthetic lab observation. Values are encrypted. Not a diagnosis."""

    __tablename__ = "observations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("people.id"), nullable=False, index=True)
    code_system: Mapped[str] = mapped_column(String(60), nullable=False)
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    display: Mapped[str] = mapped_column(String(120), nullable=False)
    unit: Mapped[str] = mapped_column(String(30), nullable=False)
    value_ciphertext: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    effective_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="final")
    source_system: Mapped[str] = mapped_column(String(80), nullable=False)
    source_record_id: Mapped[str] = mapped_column(String(120), nullable=False)
    released_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    released_by: Mapped[str | None] = mapped_column(String(80))
    correlation_id: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    __table_args__ = (
        UniqueConstraint("organization_id", "source_system", "source_record_id", name="uq_obs_source"),
        CheckConstraint(
            "status in ('final','amended','corrected','cancelled','entered-in-error')", name="ck_obs_status"
        ),
        Index("ix_obs_patient_code_time", "patient_id", "code", "effective_at"),
    )


class ConditionFlag(Base):
    """Rule-proposed flag for clinician review. Never a diagnosis."""

    __tablename__ = "condition_flags"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("people.id"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(24), nullable=False, default="condition")
    parent_flag_id: Mapped[int | None] = mapped_column(ForeignKey("condition_flags.id"))
    code_system: Mapped[str] = mapped_column(String(60), nullable=False)
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    display: Mapped[str] = mapped_column(String(120), nullable=False)
    origin: Mapped[str] = mapped_column(String(20), nullable=False, default="rule")
    protocol_key: Mapped[str] = mapped_column(String(80), nullable=False)
    protocol_version: Mapped[int] = mapped_column(Integer, nullable=False)
    protocol_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(14), nullable=False, default="proposed")
    proposed_by: Mapped[str] = mapped_column(String(80), nullable=False)
    reviewed_by: Mapped[str | None] = mapped_column(String(80))
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    reason_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary)
    correlation_id: Mapped[str] = mapped_column(String(80), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(120), nullable=False)
    proposal_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    __table_args__ = (
        UniqueConstraint("organization_id", "idempotency_key", name="uq_flag_idem"),
        CheckConstraint("kind in ('condition','complication_signal')", name="ck_flag_kind"),
        CheckConstraint("origin in ('rule','clinician')", name="ck_flag_origin"),
        CheckConstraint(
            "status in ('proposed','under_review','confirmed','dismissed','superseded')", name="ck_flag_status"
        ),
    )


class ConditionFlagEvidence(Base):
    __tablename__ = "condition_flag_evidence"
    flag_id: Mapped[int] = mapped_column(ForeignKey("condition_flags.id"), primary_key=True)
    observation_id: Mapped[int] = mapped_column(ForeignKey("observations.id"), primary_key=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False, default="supporting")
    __table_args__ = (CheckConstraint("role in ('supporting','contradicting')", name="ck_flag_evidence_role"),)


class PathwayRelease(Base):
    """Clinician-released results and education for a confirmed flag. Synthetic demonstration only."""

    __tablename__ = "pathway_releases"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("people.id"), nullable=False, index=True)
    flag_id: Mapped[int] = mapped_column(ForeignKey("condition_flags.id"), nullable=False)
    released_by: Mapped[str] = mapped_column(ForeignKey("people.id"), nullable=False)
    message_ciphertext: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    observation_ids: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    education_assignment_ids: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    first_viewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    view_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    correlation_id: Mapped[str] = mapped_column(String(80), nullable=False)
    channel: Mapped[str] = mapped_column(String(20), nullable=False, default="staffmissive")
    __table_args__ = (CheckConstraint("channel in ('staffmissive','external')", name="ck_release_channel"),)
