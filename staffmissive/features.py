"""Optional, org-enabled features. Each route refuses (404 "Feature not enabled") unless the org's accepted
configuration turns it on. Defaults are OFF for every org."""

from __future__ import annotations

import base64
import binascii
import hashlib
import secrets
from collections.abc import Callable, Iterator
from datetime import timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit, files, orgconfig, presend, safety
from .access import active_relationship, org_person
from .auth import Principal, get_principal, require_role
from .crypto import FieldCipher
from .db import utcnow
from .models import (
    AppointmentRequest,
    Assignment,
    Attachment,
    BreakGlassGrant,
    ContentAssignment,
    ContentPin,
    Feedback,
    HomeReading,
    Instrument,
    Message,
    MessageThread,
    Person,
    Reminder,
    Response,
)
from .policy import CLINICAL_ROLES, require_capability
from .sanitize import clean_text, escape_for_output

router = APIRouter()
IntId = Annotated[int, Path(ge=1, le=2**31 - 1)]
StrId = Annotated[str, Path(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9._:-]+$")]
SlugStr = Annotated[str, Field(min_length=1, max_length=120, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")]

PATIENT_SUBMITTED = "Patient-submitted. Not reviewed by your care team."
READING_LABEL = "Observed reading behavior only. Does not indicate understanding."
FEEDBACK_NOTICE = (
    "Thank you. Feedback goes to our patient-experience team and is not part of your medical messages. "
    "It is not monitored for emergencies: call 911 or 988 if you need help now."
)
CARE_PLAN_TEMPLATES = {
    "check_app": "You have an update waiting in your care app.",
    "upcoming_visit": "Please check your care app about an upcoming visit.",
    "care_plan_task": "You have a care plan task waiting in your care app.",
}
READING_KINDS = {
    "blood_pressure_systolic": "mmHg",
    "blood_pressure_diastolic": "mmHg",
    "heart_rate": "bpm",
    "weight": "kg",
    "blood_glucose": "mg/dL",
    "temperature": "C",
    "oxygen_saturation": "%",
}


def _db(request: Request) -> Iterator[Session]:
    yield from request.app.state.db.session()


def _cipher(request: Request) -> FieldCipher:
    c: FieldCipher = request.app.state.cipher
    return c


DB = Annotated[Session, Depends(_db)]
Cipher = Annotated[FieldCipher, Depends(_cipher)]
Patient = Annotated[Principal, Depends(require_role("patient"))]
AnyUser = Annotated[Principal, Depends(get_principal)]
FrontDesk = Annotated[Principal, Depends(require_capability("appointments.manage"))]
ResultReader = Annotated[Principal, Depends(require_capability("results.read"))]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


def feature(db: Session, org: str, name: str) -> orgconfig.OrgSettings:
    s = orgconfig.effective(db, org)
    if not getattr(s.features, name):
        raise HTTPException(404, "Feature not enabled")
    return s


def _staff(p: Principal) -> None:
    if p.role not in CLINICAL_ROLES:
        raise HTTPException(403, "Insufficient role")


def _patient_in_care(db: Session, p: Principal, patient_id: str, action: str) -> Person:
    pat = org_person(db, p.organization_id, patient_id, "patient")
    if pat is None or not active_relationship(db, p.organization_id, p.id, pat.id):
        audit.record_denied(db, org=p.organization_id, actor=p.id, action=action, rtype="patient", rid=patient_id)
        raise HTTPException(404, "Patient not found")
    return pat


# ======================================================================= break-glass
class BreakGlassIn(_In):
    patient_id: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9._:-]+$")
    reason: str = Field(min_length=20, max_length=1000)


class ReviewIn(_In):
    outcome: Literal["appropriate", "inappropriate"]


@router.post("/break-glass")
def break_glass(payload: BreakGlassIn, db: DB, p: AnyUser, cipher: Cipher) -> dict[str, Any]:
    _staff(p)
    s = feature(db, p.organization_id, "break_glass")
    pat = org_person(db, p.organization_id, payload.patient_id, "patient")
    if pat is None:
        audit.record_denied(
            db, org=p.organization_id, actor=p.id, action="breakglass.grant", rtype="patient", rid=payload.patient_id
        )
        raise HTTPException(404, "Patient not found")
    reason = clean_text(payload.reason)
    if len(reason) < 20:
        raise HTTPException(422, "A specific reason is required")
    now = utcnow()
    g = BreakGlassGrant(
        organization_id=p.organization_id,
        staff_id=p.id,
        patient_id=pat.id,
        reason_ciphertext=cipher.encrypt(reason),
        granted_at=now,
        expires_at=now + timedelta(minutes=s.break_glass_max_minutes),
    )
    db.add(g)
    db.flush()
    audit.record(db, org=p.organization_id, actor=p.id, action="breakglass.grant", rtype="break_glass", rid=g.id)
    if s.privacy_officer_id is None:  # pragma: no cover - OrgSettings validation guarantees it
        raise HTTPException(409, "Privacy officer not configured")
    safety.raise_alert(
        db,
        org=p.organization_id,
        kind="break_glass_review",
        recipient_id=s.privacy_officer_id,
        ref=f"break_glass:{g.id}",
        patient_id=pat.id,
        priority="high",
        detail={"grant_id": g.id, "staff_id": p.id},
        actor=p.id,
    )
    db.commit()
    return {"grant_id": g.id, "patient_id": pat.id, "expires_at": g.expires_at.isoformat()}


def _grant(db: Session, p: Principal, grant_id: int) -> BreakGlassGrant:
    feature(db, p.organization_id, "break_glass")
    g = db.get(BreakGlassGrant, grant_id)
    if g is None or g.staff_id != p.id or g.organization_id != p.organization_id or utcnow() >= g.expires_at:
        audit.record_denied(
            db, org=p.organization_id, actor=p.id, action="breakglass.read", rtype="break_glass", rid=grant_id
        )
        raise HTTPException(404, "No active emergency access")
    return g


@router.get("/break-glass/{grant_id}/results")
def break_glass_results(grant_id: IntId, db: DB, p: AnyUser) -> dict[str, Any]:
    g = _grant(db, p, grant_id)
    rows = db.execute(
        select(Assignment, Response)
        .join(Response, Response.assignment_id == Assignment.id)
        .where(Assignment.patient_id == g.patient_id, Assignment.organization_id == g.organization_id)
        .order_by(Response.submitted_at)
    ).all()
    audit.record(
        db, org=p.organization_id, actor=p.id, action="breakglass.read.results", rtype="patient", rid=g.patient_id
    )
    db.commit()
    return {
        "access": "emergency",
        "patient_id": g.patient_id,
        "results": [
            {
                "assignment_id": a.id,
                "instrument_id": a.instrument_id,
                "instrument_version": a.instrument_version,
                "score": r.demo_score,
                "submitted_at": r.submitted_at.isoformat(),
            }
            for a, r in rows
        ],
    }


@router.get("/break-glass/{grant_id}/threads")
def break_glass_threads(grant_id: IntId, db: DB, p: AnyUser, cipher: Cipher) -> dict[str, Any]:
    g = _grant(db, p, grant_id)
    threads = db.scalars(
        select(MessageThread)
        .where(MessageThread.patient_id == g.patient_id, MessageThread.organization_id == g.organization_id)
        .order_by(MessageThread.id)
    ).all()
    out = []
    for t in threads:
        msgs = db.scalars(select(Message).where(Message.thread_id == t.id).order_by(Message.id)).all()
        out.append(
            {
                "id": t.id,
                "subject": escape_for_output(cipher.decrypt(t.subject_ciphertext)),
                "messages": [
                    {
                        "id": m.id,
                        "sender_id": m.sender_id,
                        "body": escape_for_output(cipher.decrypt(m.body_ciphertext)) if m.body_ciphertext else None,
                    }
                    for m in msgs
                ],
            }
        )
    audit.record(
        db, org=p.organization_id, actor=p.id, action="breakglass.read.threads", rtype="patient", rid=g.patient_id
    )
    db.commit()
    return {"access": "emergency", "patient_id": g.patient_id, "threads": out}


def _privacy_officer(db: Session, p: Principal) -> None:
    s = feature(db, p.organization_id, "break_glass")
    if p.id != s.privacy_officer_id:
        raise HTTPException(403, "Privacy officer only")


@router.get("/privacy/break-glass")
def break_glass_queue(db: DB, p: AnyUser, cipher: Cipher, pending: bool = True) -> list[dict[str, Any]]:
    _privacy_officer(db, p)
    q = select(BreakGlassGrant).where(BreakGlassGrant.organization_id == p.organization_id)
    if pending:
        q = q.where(BreakGlassGrant.reviewed_at.is_(None))
    rows = db.scalars(q.order_by(BreakGlassGrant.id)).all()
    audit.record(
        db, org=p.organization_id, actor=p.id, action="breakglass.queue.read", rtype="break_glass", rid="queue"
    )
    db.commit()
    return [
        {
            "id": g.id,
            "staff_id": g.staff_id,
            "patient_id": g.patient_id,
            "reason": escape_for_output(cipher.decrypt(g.reason_ciphertext)),
            "granted_at": g.granted_at.isoformat(),
            "expires_at": g.expires_at.isoformat(),
            "review_outcome": g.review_outcome,
        }
        for g in rows
    ]


@router.post("/privacy/break-glass/{grant_id}/review")
def break_glass_review(grant_id: IntId, payload: ReviewIn, db: DB, p: AnyUser) -> dict[str, Any]:
    _privacy_officer(db, p)
    g = db.get(BreakGlassGrant, grant_id)
    if g is None or g.organization_id != p.organization_id:
        raise HTTPException(404, "Grant not found")
    if g.reviewed_at is not None:
        raise HTTPException(409, "Already reviewed")
    if g.staff_id == p.id:
        raise HTTPException(409, "A privacy officer cannot review their own emergency access")
    g.reviewed_by, g.reviewed_at, g.review_outcome = p.id, utcnow(), payload.outcome
    audit.record(
        db,
        org=p.organization_id,
        actor=p.id,
        action=f"breakglass.review.{payload.outcome}",
        rtype="break_glass",
        rid=g.id,
    )
    db.commit()
    return {"id": g.id, "review_outcome": g.review_outcome}


# ======================================================================= appointments
class AppointmentIn(_In):
    preferred_window: Literal["morning", "afternoon", "any"] = "any"


class AppointmentClose(_In):
    outcome: Literal["called_back", "unreachable", "cancelled"]


@router.get("/patient/appointments")
def appointments_info(db: DB, p: Patient) -> dict[str, Any]:
    s = orgconfig.effective(db, p.organization_id)
    out: dict[str, Any] = {"mode": s.appointments_mode, "books_automatically": False}
    if s.appointments_mode == "scheduling_link":
        out["scheduling_url"] = s.scheduling_url
    return out


@router.post("/patient/appointment-requests")
def request_appointment(payload: AppointmentIn, db: DB, p: Patient) -> dict[str, Any]:
    if orgconfig.effective(db, p.organization_id).appointments_mode != "callback":
        raise HTTPException(404, "Feature not enabled")
    r = AppointmentRequest(
        organization_id=p.organization_id, patient_id=p.id, preferred_window=payload.preferred_window
    )
    db.add(r)
    db.flush()
    audit.record(
        db, org=p.organization_id, actor=p.id, action="appointment.request", rtype="appointment_request", rid=r.id
    )
    db.commit()
    return {"id": r.id, "status": r.status, "notice": "The front desk will call you back. Nothing has been booked yet."}


@router.get("/front-desk/appointment-requests")
def list_appointment_requests(db: DB, p: FrontDesk) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(AppointmentRequest)
        .where(AppointmentRequest.organization_id == p.organization_id, AppointmentRequest.status == "open")
        .order_by(AppointmentRequest.id)
    ).all()
    audit.record(db, org=p.organization_id, actor=p.id, action="appointment.list", rtype="person", rid=p.id)
    db.commit()
    return [
        {
            "id": r.id,
            "patient_id": r.patient_id,
            "preferred_window": r.preferred_window,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


@router.post("/front-desk/appointment-requests/{request_id}/close")
def close_appointment_request(request_id: IntId, payload: AppointmentClose, db: DB, p: FrontDesk) -> dict[str, Any]:
    r = db.get(AppointmentRequest, request_id)
    if r is None or r.organization_id != p.organization_id:
        raise HTTPException(404, "Request not found")
    if r.status != "open":
        raise HTTPException(409, "Request already closed")
    r.status, r.handled_by, r.handled_at = payload.outcome, p.id, utcnow()
    audit.record(
        db, org=p.organization_id, actor=p.id, action="appointment.close", rtype="appointment_request", rid=r.id
    )
    db.commit()
    return {"id": r.id, "status": r.status}


# ======================================================================= video visits
@router.get("/patient/video-visit")
def video_visit(db: DB, p: Patient) -> dict[str, Any]:
    s = feature(db, p.organization_id, "video_visits")
    return {"url": s.video_visit_url, "provider": "organization's video service"}


# ======================================================================= feedback channel
class FeedbackIn(_In):
    body: str = Field(min_length=1, max_length=4000)


@router.post("/patient/feedback")
def submit_feedback(payload: FeedbackIn, db: DB, p: Patient, cipher: Cipher) -> dict[str, Any]:
    s = feature(db, p.organization_id, "feedback_channel")
    body = clean_text(payload.body)
    if not body:
        raise HTTPException(422, "Feedback cannot be blank")
    flagged = presend.harm_flag(body)
    f = Feedback(
        organization_id=p.organization_id, patient_id=p.id, body_ciphertext=cipher.encrypt(body), harm_flag=flagged
    )
    db.add(f)
    db.flush()
    audit.record(db, org=p.organization_id, actor=p.id, action="feedback.submit", rtype="feedback", rid=f.id)
    if s.patient_experience_contact_id is None:  # pragma: no cover - OrgSettings validation guarantees it
        raise HTTPException(409, "Patient-experience contact not configured")
    safety.raise_alert(
        db,
        org=p.organization_id,
        kind="feedback_possible_harm" if flagged else "feedback",
        recipient_id=s.patient_experience_contact_id,
        ref=f"feedback:{f.id}",
        patient_id=p.id,
        priority="high" if flagged else "normal",
        detail={"feedback_id": f.id, "harm_keywords": flagged},
        actor=p.id,
    )
    db.commit()
    return {"id": f.id, "notice": FEEDBACK_NOTICE}


@router.get("/feedback")
def list_feedback(db: DB, p: AnyUser, cipher: Cipher) -> list[dict[str, Any]]:
    s = feature(db, p.organization_id, "feedback_channel")
    if p.id != s.patient_experience_contact_id:
        raise HTTPException(403, "Patient-experience contact only")
    rows = db.scalars(select(Feedback).where(Feedback.organization_id == p.organization_id).order_by(Feedback.id)).all()
    audit.record(db, org=p.organization_id, actor=p.id, action="feedback.list", rtype="person", rid=p.id)
    db.commit()
    return [
        {
            "id": f.id,
            "patient_id": f.patient_id,
            "body": escape_for_output(cipher.decrypt(f.body_ciphertext)),
            "harm_keywords_flagged": f.harm_flag,
            "created_at": f.created_at.isoformat(),
        }
        for f in rows
    ]


# ======================================================================= home readings
class ReadingIn(_In):
    kind: Literal[
        "blood_pressure_systolic",
        "blood_pressure_diastolic",
        "heart_rate",
        "weight",
        "blood_glucose",
        "temperature",
        "oxygen_saturation",
    ]
    value: float = Field(ge=0, le=100000)
    measured_at: AwareDatetime


@router.post("/patient/readings")
def submit_reading(payload: ReadingIn, db: DB, p: Patient, cipher: Cipher) -> dict[str, Any]:
    feature(db, p.organization_id, "home_readings")
    if payload.measured_at > utcnow() + timedelta(minutes=5):
        raise HTTPException(422, "measured_at cannot be in the future")
    r = HomeReading(
        organization_id=p.organization_id,
        patient_id=p.id,
        kind=payload.kind,
        value_ciphertext=cipher.encrypt(repr(payload.value)),
        unit=READING_KINDS[payload.kind],
        measured_at=payload.measured_at,
    )
    db.add(r)
    db.flush()
    audit.record(db, org=p.organization_id, actor=p.id, action="reading.submit", rtype="home_reading", rid=r.id)
    db.commit()
    # Send-only: no thresholds, no interpretation, no promised response time.
    return {"id": r.id, "label": "Patient-reported, not reviewed", "notice": "Sent to your care team."}


@router.get("/provider/patients/{patient_id}/readings")
def list_readings(patient_id: StrId, db: DB, p: ResultReader, cipher: Cipher) -> list[dict[str, Any]]:
    feature(db, p.organization_id, "home_readings")
    _patient_in_care(db, p, patient_id, "reading.read")
    rows = db.scalars(
        select(HomeReading)
        .where(HomeReading.patient_id == patient_id, HomeReading.organization_id == p.organization_id)
        .order_by(HomeReading.measured_at)
    ).all()
    out = []
    now = utcnow()
    for r in rows:
        out.append(
            {
                "id": r.id,
                "kind": r.kind,
                "value": float(cipher.decrypt(r.value_ciphertext)),
                "unit": r.unit,
                "measured_at": r.measured_at.isoformat(),
                "label": "Patient-reported, reviewed" if r.reviewed_at else "Patient-reported, not reviewed",
            }
        )
        if r.reviewed_at is None:
            r.reviewed_by, r.reviewed_at = p.id, now
    audit.record(db, org=p.organization_id, actor=p.id, action="reading.read", rtype="patient", rid=patient_id)
    db.commit()
    return out


# ======================================================================= attachments
class AttachmentIn(_In):
    content_type: Literal["image/png", "image/jpeg", "application/pdf"]
    data_b64: str = Field(min_length=4, max_length=30 * 1024 * 1024)


def _thread_for(db: Session, p: Principal, thread_id: int) -> MessageThread:
    from .main import authorized_thread  # local import: shared participant check

    return authorized_thread(db, p, thread_id)


@router.post("/messages/threads/{thread_id}/attachments")
def upload_attachment(
    thread_id: IntId, payload: AttachmentIn, request: Request, db: DB, p: Patient, cipher: Cipher
) -> dict[str, Any]:
    s = feature(db, p.organization_id, "patient_attachments")
    t = _thread_for(db, p, thread_id)
    scanner: Callable[[bytes], bool] | None = request.app.state.malware_scanner
    if scanner is None:
        raise HTTPException(503, "Attachment scanning is not configured")
    try:
        raw = base64.b64decode(payload.data_b64, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(422, "Invalid base64") from None
    if len(raw) > s.attachment_max_bytes:
        raise HTTPException(413, "Attachment too large")
    try:
        kind, clean = files.sanitize(raw, payload.content_type)
    except files.FileRejected as exc:
        raise HTTPException(415, str(exc)) from None
    if not scanner(clean):
        audit.record_denied(
            db, org=p.organization_id, actor=p.id, action="attachment.malware", rtype="thread", rid=t.id
        )
        raise HTTPException(422, "Attachment rejected by malware scan")
    a = Attachment(
        organization_id=p.organization_id,
        thread_id=t.id,
        uploaded_by=p.id,
        content_type=kind,
        size_bytes=len(clean),
        sha256=hashlib.sha256(clean).hexdigest(),
        data_ciphertext=cipher.encrypt(base64.b64encode(clean).decode()),
        scan_result="clean",
    )
    db.add(a)
    db.flush()
    audit.record(db, org=p.organization_id, actor=p.id, action="attachment.upload", rtype="attachment", rid=a.id)
    db.commit()
    return {
        "id": a.id,
        "content_type": kind,
        "size_bytes": a.size_bytes,
        "label": PATIENT_SUBMITTED,
        "ai_analysis": "never",
    }


@router.get("/messages/threads/{thread_id}/attachments/{attachment_id}")
def get_attachment(thread_id: IntId, attachment_id: IntId, db: DB, p: AnyUser, cipher: Cipher) -> dict[str, Any]:
    feature(db, p.organization_id, "patient_attachments")
    t = _thread_for(db, p, thread_id)
    a = db.get(Attachment, attachment_id)
    if a is None or a.thread_id != t.id:
        raise HTTPException(404, "Attachment not found")
    label = PATIENT_SUBMITTED if a.reviewed_at is None else "Patient-submitted. Reviewed by your care team."
    if p.role != "patient" and a.reviewed_at is None:
        a.reviewed_by, a.reviewed_at = p.id, utcnow()
    audit.record(db, org=p.organization_id, actor=p.id, action="attachment.read", rtype="attachment", rid=a.id)
    db.commit()
    return {
        "id": a.id,
        "content_type": a.content_type,
        "sha256": a.sha256,
        "label": label,
        "ai_analysis": "never",
        "data_b64": cipher.decrypt(a.data_ciphertext),
    }


# ======================================================================= pre-send warnings
class PresendIn(_In):
    body: str = Field(min_length=1, max_length=4000)
    sensitive: bool = False


@router.post("/messages/threads/{thread_id}/presend-check")
def presend_check(thread_id: IntId, payload: PresendIn, db: DB, p: AnyUser) -> dict[str, Any]:
    _staff(p)
    t = _thread_for(db, p, thread_id)
    w = presend.warnings(
        db,
        org=p.organization_id,
        thread_patient_id=t.patient_id,
        body=payload.body,
        labeled_sensitive=payload.sensitive,
    )
    return {"warnings": w, "blocking": False}


# ======================================================================= research export
@router.post("/patient/research-opt-out")
def research_opt_out(db: DB, p: Patient, opt_out: bool = True) -> dict[str, Any]:
    me = db.get(Person, p.id)
    if me is None:  # pragma: no cover - principal was loaded from this row
        raise HTTPException(404, "Not found")
    me.research_opt_out = opt_out
    audit.record(
        db,
        org=p.organization_id,
        actor=p.id,
        action=f"research.opt_out.{str(opt_out).lower()}",
        rtype="person",
        rid=p.id,
    )
    db.commit()
    return {"research_opt_out": opt_out}


@router.get("/admin/research-export")
def research_export(db: DB, p: AnyUser) -> dict[str, Any]:
    s = feature(db, p.organization_id, "research_export")
    if p.role == "patient" or p.id != s.privacy_officer_id:
        raise HTTPException(403, "Privacy officer only")
    rows = db.execute(
        select(Assignment, Response, Person, Instrument)
        .join(Response, Response.assignment_id == Assignment.id)
        .join(Person, Person.id == Assignment.patient_id)
        .join(Instrument, Instrument.id == Assignment.instrument_id)
        .where(Assignment.organization_id == p.organization_id, Person.research_opt_out.is_(False))
        .order_by(Assignment.patient_id, Response.submitted_at)
    ).all()
    # Safe Harbor: no direct identifiers, per-export random subject codes, dates reduced to year only.
    codes: dict[str, str] = {}
    records = []
    for a, r, person, inst in rows:
        code = codes.setdefault(person.id, secrets.token_hex(8))
        records.append(
            {
                "subject": code,
                "instrument": inst.scoring or inst.id,
                "instrument_version": a.instrument_version,
                "score": r.demo_score,
                "year": r.submitted_at.year,
            }
        )
    audit.record(
        db, org=p.organization_id, actor=p.id, action="research.export", rtype="export", rid=f"rows={len(records)}"
    )
    db.commit()
    return {
        "method": "HIPAA Safe Harbor (identifiers removed; dates reduced to year; random per-export subject codes)",
        "opt_outs_excluded": True,
        "records": records,
    }


# ======================================================================= care-plan reminders
class CarePlanReminderIn(_In):
    template: Literal["check_app", "upcoming_visit", "care_plan_task"]


@router.post("/provider/patients/{patient_id}/care-plan-reminders")
def care_plan_reminder(patient_id: StrId, payload: CarePlanReminderIn, db: DB, p: ResultReader) -> dict[str, Any]:
    feature(db, p.organization_id, "care_plan_reminders")
    pat = _patient_in_care(db, p, patient_id, "reminder.create")
    if pat.care_status != "active":
        raise HTTPException(409, f"Patient is {pat.care_status}; reminders are stopped")
    r = Reminder(
        organization_id=p.organization_id,
        patient_id=pat.id,
        kind="care_plan",
        ref=f"{payload.template}:{secrets.token_hex(8)}",
    )
    db.add(r)
    db.flush()
    audit.record(db, org=p.organization_id, actor=p.id, action="reminder.create", rtype="reminder", rid=r.id)
    db.commit()
    return {"id": r.id, "text": CARE_PLAN_TEMPLATES[payload.template]}


# ======================================================================= assigned content: observed reading
class ContentAssignIn(_In):
    slug: SlugStr


class ReadingEventIn(_In):
    event: Literal["open", "progress"]
    scroll_pct: int = Field(default=0, ge=0, le=100)
    seconds: int = Field(default=0, ge=0, le=3600)


@router.post("/provider/patients/{patient_id}/content-assignments")
def assign_content(patient_id: StrId, payload: ContentAssignIn, db: DB, p: ResultReader) -> dict[str, Any]:
    pat = _patient_in_care(db, p, patient_id, "content.assign")
    pin = db.scalars(
        select(ContentPin).where(
            ContentPin.organization_id == p.organization_id,
            ContentPin.slug == payload.slug,
            ContentPin.approved_at.is_not(None),
            ContentPin.recalled_at.is_(None),
        )
    ).first()
    if pin is None:
        raise HTTPException(404, "Content not found")
    existing = db.scalars(
        select(ContentAssignment).where(
            ContentAssignment.patient_id == pat.id,
            ContentAssignment.slug == pin.slug,
            ContentAssignment.revision == pin.revision,
        )
    ).first()
    if existing is not None:
        return {"id": existing.id, "slug": existing.slug, "revision": existing.revision}
    ca = ContentAssignment(
        organization_id=p.organization_id, provider_id=p.id, patient_id=pat.id, slug=pin.slug, revision=pin.revision
    )
    db.add(ca)
    db.flush()
    audit.record(db, org=p.organization_id, actor=p.id, action="content.assign", rtype="content_assignment", rid=ca.id)
    db.commit()
    return {"id": ca.id, "slug": ca.slug, "revision": ca.revision}


@router.get("/patient/content-assignments")
def my_content(db: DB, p: Patient) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(ContentAssignment).where(ContentAssignment.patient_id == p.id).order_by(ContentAssignment.id)
    ).all()
    return [{"id": c.id, "slug": c.slug, "revision": c.revision} for c in rows]


@router.post("/patient/content-assignments/{ca_id}/reading")
def reading_event(ca_id: IntId, payload: ReadingEventIn, db: DB, p: Patient) -> dict[str, Any]:
    ca = db.get(ContentAssignment, ca_id)
    if ca is None or ca.patient_id != p.id:
        raise HTTPException(404, "Not found")
    first = False
    if payload.event == "open":
        first = ca.first_opened_at is None
        ca.open_count += 1
        ca.first_opened_at = ca.first_opened_at or utcnow()
    ca.max_scroll_pct = max(ca.max_scroll_pct, payload.scroll_pct)
    ca.seconds_open = min(ca.seconds_open + payload.seconds, 10**7)
    from . import pathway

    pathway.on_education_opened(db, ca, first=first)
    db.commit()
    return {"id": ca.id}


@router.get("/provider/patients/{patient_id}/content-assignments")
def content_reading(patient_id: StrId, db: DB, p: ResultReader) -> dict[str, Any]:
    _patient_in_care(db, p, patient_id, "content.reading.read")
    rows = db.scalars(
        select(ContentAssignment)
        .where(ContentAssignment.patient_id == patient_id, ContentAssignment.organization_id == p.organization_id)
        .order_by(ContentAssignment.id)
    ).all()
    audit.record(db, org=p.organization_id, actor=p.id, action="content.reading.read", rtype="patient", rid=patient_id)
    db.commit()
    return {
        "label": READING_LABEL,
        "items": [
            {
                "id": c.id,
                "slug": c.slug,
                "revision": c.revision,
                "status": "opened" if c.first_opened_at else "not opened",
                "first_opened_at": c.first_opened_at.isoformat() if c.first_opened_at else None,
                "open_count": c.open_count,
                "max_scroll_pct": c.max_scroll_pct,
                "seconds_open": c.seconds_open,
            }
            for c in rows
        ],
    }
