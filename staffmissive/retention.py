"""Retention policy hooks.

`redact_expired_messages` crypto-shreds message bodies older than the retention window for care
relationships that have ended (ciphertext removed, metadata kept). Audit events are never deleted
by the app; archive them with your log-retention tooling. Run on a schedule:
    python -m staffmissive.retention [--apply]
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .audit import record
from .db import Database, utcnow
from .models import CareRelationship, Message, MessageThread


def redact_expired_messages(db: Session, retention_days: int, now: datetime | None = None, apply: bool = False) -> int:
    cutoff = (now or utcnow()) - timedelta(days=retention_days)
    rows = db.execute(
        select(Message, MessageThread)
        .join(MessageThread, Message.thread_id == MessageThread.id)
        .join(
            CareRelationship,
            (CareRelationship.provider_id == MessageThread.provider_id)
            & (CareRelationship.patient_id == MessageThread.patient_id),
        )
        .where(Message.created_at < cutoff, Message.redacted_at.is_(None), CareRelationship.active.is_(False))
    ).all()
    if apply:
        for m, t in rows:
            m.body_ciphertext = None
            m.redacted_at = utcnow()
            record(
                db, org=t.organization_id, actor="system:retention", action="message.redact", rtype="message", rid=m.id
            )
        db.commit()
    return len(rows)


def main() -> None:  # pragma: no cover - CLI wrapper
    from .config import get_settings

    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    s = get_settings()
    db = Database(s.staffmissive_database_url)
    with db.SessionLocal() as session:
        n = redact_expired_messages(session, s.staffmissive_message_retention_days, apply=a.apply)
    print(f"{'redacted' if a.apply else 'would redact'} {n} messages")


if __name__ == "__main__":  # pragma: no cover
    main()
