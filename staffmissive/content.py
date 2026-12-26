"""Pinned content approval and safety recalls.

- A fetched guidopress revision becomes a *proposal*. Patients keep seeing the current approved pin (if any) until a
  clinician approves the proposal (locked minimum: clinician approval before patients see content).
- Safety recalls from guidopress's public feed hide matching pins immediately and alert the care team (clinicians
  who assigned the content; otherwise the org's clinical safety reviewer).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit, orgconfig, safety
from .db import utcnow
from .guidopress_client import GuidopressClient
from .models import ContentAssignment, ContentPin, ContentPinProposal, Person, RecallSyncState


def _state(db: Session) -> RecallSyncState:
    st = db.get(RecallSyncState, 1)
    if st is None:
        st = RecallSyncState(id=1, last_recalled_at=None)
        db.add(st)
        db.flush()
    return st


def apply_recall(db: Session, slug: str, revision: int, recalled_at: datetime) -> dict[str, int]:
    out = {"pins_hidden": 0, "proposals_closed": 0, "alerts": 0}
    for pin in db.scalars(
        select(ContentPin).where(
            ContentPin.slug == slug, ContentPin.revision == revision, ContentPin.recalled_at.is_(None)
        )
    ).all():
        pin.recalled_at = utcnow()
        out["pins_hidden"] += 1
        audit.record(
            db,
            org=pin.organization_id,
            actor="system",
            action="content.recalled",
            rtype="content_pin",
            rid=f"{slug}@{revision}",
        )
        recipients = set(
            db.scalars(
                select(ContentAssignment.provider_id).where(
                    ContentAssignment.organization_id == pin.organization_id,
                    ContentAssignment.slug == slug,
                    ContentAssignment.revision == revision,
                )
            ).all()
        )
        reviewer = orgconfig.effective(db, pin.organization_id).clinical_safety_reviewer_id
        if reviewer:
            recipients.add(reviewer)
        if not recipients:
            recipients = set(
                db.scalars(
                    select(Person.id).where(
                        Person.organization_id == pin.organization_id,
                        Person.role == "provider",
                        Person.is_active.is_(True),
                    )
                ).all()
            )
        for rid in sorted(recipients):
            if safety.raise_alert(
                db,
                org=pin.organization_id,
                kind="content_recalled",
                recipient_id=rid,
                ref=f"recall:{slug}@{revision}",
                patient_id=None,
                priority="high",
                detail={"slug": slug, "revision": revision, "recalled_at": recalled_at.isoformat()},
            ):
                out["alerts"] += 1
    for prop in db.scalars(
        select(ContentPinProposal).where(
            ContentPinProposal.slug == slug,
            ContentPinProposal.revision == revision,
            ContentPinProposal.status == "pending",
        )
    ).all():
        prop.status, prop.decided_by, prop.decided_at = "recalled", "system", utcnow()
        out["proposals_closed"] += 1
    return out


def sync_recalls(db: Session, client: GuidopressClient) -> dict[str, int]:
    st = _state(db)
    totals = {"recalls": 0, "pins_hidden": 0, "proposals_closed": 0, "alerts": 0}
    for r in client.fetch_recalls(st.last_recalled_at):
        res = apply_recall(db, r.slug, r.revision, r.recalled_at)
        totals["recalls"] += 1
        for k, v in res.items():
            totals[k] += v
        ts = r.recalled_at if r.recalled_at.tzinfo else r.recalled_at.replace(tzinfo=UTC)
        if st.last_recalled_at is None or ts > st.last_recalled_at:
            st.last_recalled_at = ts
    db.commit()
    return totals


def review_due(db: Session, now: datetime | None = None) -> int:
    """Alert the clinical safety reviewer when an approved pin is older than the org's review cycle."""
    now = now or utcnow()
    n = 0
    for pin in db.scalars(
        select(ContentPin).where(ContentPin.approved_at.is_not(None), ContentPin.recalled_at.is_(None))
    ).all():
        s = orgconfig.effective(db, pin.organization_id)
        if pin.approved_at is None or s.clinical_safety_reviewer_id is None:
            continue
        if pin.approved_at + timedelta(days=round(s.content_review_months * 30.44)) <= now and safety.raise_alert(
            db,
            org=pin.organization_id,
            kind="content_review_due",
            recipient_id=s.clinical_safety_reviewer_id,
            ref=f"pin:{pin.slug}@{pin.revision}",
            patient_id=None,
            detail={"slug": pin.slug, "revision": pin.revision},
        ):
            n += 1
    return n
