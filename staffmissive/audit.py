"""Tamper-evident audit log: each row's hash covers its fields and the previous row's hash."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .db import utcnow
from .models import AuditEvent

GENESIS = "0" * 64


def _digest(prev_hash: str, e: AuditEvent) -> str:
    payload = json.dumps(
        {
            "prev": prev_hash,
            "org": e.organization_id,
            "actor": e.actor_id,
            "action": e.action,
            "type": e.resource_type,
            "rid": e.resource_id,
            "outcome": e.outcome,
            "at": e.created_at.isoformat(),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def record(
    db: Session, *, org: str, actor: str, action: str, rtype: str, rid: object, outcome: str = "success"
) -> AuditEvent:
    """Append an audit event in the caller's transaction (atomic with the audited change)."""
    if db.get_bind().dialect.name == "postgresql":
        # Serialize chain appends across concurrent transactions.
        db.execute(text("SELECT pg_advisory_xact_lock(724001)"))
    last = db.scalars(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(1)).first()
    prev = last.hash if last else GENESIS
    ev = AuditEvent(
        organization_id=org,
        actor_id=actor,
        action=action,
        resource_type=rtype,
        resource_id=str(rid)[:120],
        outcome=outcome,
        created_at=utcnow(),
        prev_hash=prev,
    )
    ev.hash = _digest(prev, ev)
    db.add(ev)
    db.flush()
    return ev


def record_denied(db: Session, **kw: object) -> None:
    """Persist a denial event even though the request will fail."""
    db.rollback()
    record(db, outcome="denied", **kw)  # type: ignore[arg-type]
    db.commit()


@dataclass
class ChainStatus:
    valid: bool
    checked: int
    first_bad_id: int | None = None


def verify_chain(db: Session, batch: int = 1000) -> ChainStatus:
    prev = GENESIS
    checked = 0
    last_id = 0
    while True:
        rows = db.scalars(select(AuditEvent).where(AuditEvent.id > last_id).order_by(AuditEvent.id).limit(batch)).all()
        if not rows:
            return ChainStatus(True, checked)
        for e in rows:
            if e.prev_hash != prev or _digest(prev, e) != e.hash:
                return ChainStatus(False, checked, e.id)
            prev = e.hash
            checked += 1
            last_id = e.id
