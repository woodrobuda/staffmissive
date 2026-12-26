"""Safety workflows: self-harm survey alerts, care status (discharge/death), clinician departure."""

from __future__ import annotations

import json
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit, orgconfig
from .db import utcnow
from .models import (
    Assignment,
    CareAlert,
    CareRelationship,
    MessageThread,
    PatientNotice,
    Person,
    Reminder,
    Response,
)

CARE_TEAM_CHANGE_NOTICE = (
    "Your care team has changed. Your messages and records are still here, and a member of your care team "
    "will continue to help you."
)
NOTICE_TEXT = {"care_team_change": CARE_TEAM_CHANGE_NOTICE}
OUTBOUND_BLOCKED = "Patient is {status}; outbound messages are blocked. Records are kept."


def raise_alert(
    db: Session,
    *,
    org: str,
    kind: str,
    recipient_id: str,
    ref: str,
    patient_id: str | None,
    priority: str = "normal",
    detail: dict[str, Any] | None = None,
    actor: str = "system",
) -> CareAlert | None:
    """Create a staff alert once per (kind, ref, recipient). Returns None if it already existed."""
    exists = db.scalars(
        select(CareAlert).where(CareAlert.kind == kind, CareAlert.ref == ref, CareAlert.recipient_id == recipient_id)
    ).first()
    if exists is not None:
        return None
    a = CareAlert(
        organization_id=org,
        kind=kind,
        priority=priority,
        patient_id=patient_id,
        recipient_id=recipient_id,
        ref=ref[:120],
        detail_json=json.dumps(detail or {}, sort_keys=True),
    )
    db.add(a)
    db.flush()
    audit.record(db, org=org, actor=actor, action=f"alert.{kind}", rtype="care_alert", rid=a.id)
    return a


def _active_staff(db: Session, org: str, pid: str | None) -> Person | None:
    if not pid:
        return None
    p = db.get(Person, pid)
    if p is None or not p.is_active or p.organization_id != org or p.role == "patient":
        return None
    return p


def self_harm_alert(db: Session, a: Assignment, actor: str) -> None:
    """Locked minimum: notify the org's assigned safety contact (fallback: the assigning clinician)."""
    settings = orgconfig.effective(db, a.organization_id)
    contact = _active_staff(db, a.organization_id, settings.safety_contact_id)
    recipients = {contact.id if contact else a.provider_id}
    for rid in recipients:
        raise_alert(
            db,
            org=a.organization_id,
            kind="self_harm_item",
            recipient_id=rid,
            ref=f"assignment:{a.id}",
            patient_id=a.patient_id,
            priority="urgent",
            detail={"assignment_id": a.id, "instrument_id": a.instrument_id},
            actor=actor,
        )


def patient_is_reachable(db: Session, patient_id: str) -> tuple[bool, str]:
    p = db.get(Person, patient_id)
    status = p.care_status if p else "unknown"
    return status == "active", status


def ensure_outbound_allowed(db: Session, *, org: str, actor: str, patient_id: str, rtype: str, rid: object) -> None:
    ok, status = patient_is_reachable(db, patient_id)
    if not ok:
        audit.record_denied(db, org=org, actor=actor, action="message.outbound_blocked", rtype=rtype, rid=rid)
        raise HTTPException(409, OUTBOUND_BLOCKED.format(status=status))


def set_care_status(db: Session, *, patient: Person, status: str, actor: str) -> dict[str, int]:
    if patient.care_status == "deceased" and status != "deceased":
        raise HTTPException(409, "A deceased status cannot be reverted")
    if patient.care_status == status:
        raise HTTPException(409, f"Patient is already {status}")
    patient.care_status, patient.care_status_changed_at = status, utcnow()
    stopped = 0
    if status != "active":
        # Immediately stop surveys and reminders. Records are kept.
        for a in db.scalars(
            select(Assignment).where(Assignment.patient_id == patient.id, Assignment.status == "assigned")
        ).all():
            a.status = "cancelled"
            stopped += 1
        for r in db.scalars(
            select(Reminder).where(Reminder.patient_id == patient.id, Reminder.status == "queued")
        ).all():
            r.status = "cancelled"
            stopped += 1
    audit.record(
        db,
        org=patient.organization_id,
        actor=actor,
        action=f"patient.care_status.{status}",
        rtype="person",
        rid=patient.id,
    )
    return {"stopped_items": stopped}


def deprovision_staff(
    db: Session, *, org: str, departing: Person, successor: Person | None, actor: str
) -> dict[str, int]:
    """Locked minimum: reassign a departing clinician's open work to a named colleague, then remove access."""
    clinical = departing.role in ("provider", "nurse")
    if clinical and successor is None:
        raise HTTPException(422, "A named successor colleague is required before removing a clinician's access")
    counts = {"threads": 0, "assignments": 0, "unreviewed_results": 0, "relationships": 0, "alerts": 0, "patients": 0}
    if clinical and successor is not None:
        patients: set[str] = set()
        for rel in db.scalars(
            select(CareRelationship).where(
                CareRelationship.provider_id == departing.id,
                CareRelationship.organization_id == org,
                CareRelationship.active.is_(True),
            )
        ).all():
            patients.add(rel.patient_id)
            succ_rel = db.scalars(
                select(CareRelationship).where(
                    CareRelationship.provider_id == successor.id, CareRelationship.patient_id == rel.patient_id
                )
            ).first()
            if succ_rel is None:
                db.add(CareRelationship(organization_id=org, provider_id=successor.id, patient_id=rel.patient_id))
            elif not succ_rel.active:
                succ_rel.active, succ_rel.ended_at = True, None
            rel.active, rel.ended_at = False, utcnow()
            counts["relationships"] += 1
        for t in db.scalars(
            select(MessageThread).where(MessageThread.provider_id == departing.id, MessageThread.organization_id == org)
        ).all():
            if t.patient_id in patients:
                t.provider_id = successor.id
                counts["threads"] += 1
        for a in db.scalars(
            select(Assignment).where(Assignment.provider_id == departing.id, Assignment.organization_id == org)
        ).all():
            if a.patient_id not in patients:
                continue
            unreviewed = db.scalars(
                select(Response).where(Response.assignment_id == a.id, Response.reviewed_at.is_(None))
            ).first()
            if a.status == "assigned" or unreviewed is not None:
                a.provider_id = successor.id
                counts["assignments"] += 1
                if unreviewed is not None:
                    counts["unreviewed_results"] += 1
        for al in db.scalars(
            select(CareAlert).where(CareAlert.recipient_id == departing.id, CareAlert.acknowledged_at.is_(None))
        ).all():
            al.recipient_id = successor.id
            counts["alerts"] += 1
        for pid in sorted(patients):
            db.add(PatientNotice(organization_id=org, patient_id=pid, kind="care_team_change"))
            audit.record(db, org=org, actor=actor, action="care.reassign", rtype="person", rid=pid)
        counts["patients"] = len(patients)
    db.flush()
    departing.is_active = False
    audit.record(db, org=org, actor=actor, action="staff.deprovision", rtype="person", rid=departing.id)
    return counts
