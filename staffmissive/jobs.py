"""Periodic sweeps (run from cron / a scheduler): `python -m staffmissive.jobs`.

- one PHI-free reminder per open survey assignment, within 24 h of its due time
- neutral "started, not completed" flags for surveys that passed their due time; consecutive misses raise a
  higher-priority outreach flag (org threshold)
- staff alert when patient-reported results stay unreviewed past the org's stated time
Reminders and prompts are never created for discharged or deceased patients.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import content, orgconfig, pathway, safety
from .access import care_team
from .crypto import FieldCipher
from .db import utcnow
from .models import Assignment, HomeReading, Person, Reminder, Response, SurveyProgress

REMINDER_WINDOW = timedelta(hours=24)


def _patient_active(db: Session, pid: str) -> bool:
    p = db.get(Person, pid)
    return p is not None and p.is_active and p.care_status == "active"


def _incomplete_streak(db: Session, a: Assignment) -> int:
    """Consecutive past-due, uncompleted assignments of this instrument for this patient, newest first."""
    rows = db.scalars(
        select(Assignment)
        .where(
            Assignment.patient_id == a.patient_id,
            Assignment.instrument_id == a.instrument_id,
            Assignment.id <= a.id,
            Assignment.status != "cancelled",
        )
        .order_by(Assignment.id.desc())
    ).all()
    streak = 0
    for r in rows:
        if r.status == "completed":
            break
        streak += 1
    return streak


def run_sweeps(db: Session, cipher: FieldCipher, now: datetime | None = None) -> dict[str, int]:
    now = now or utcnow()
    out = {
        "reminders": 0,
        "incomplete_flags": 0,
        "unreviewed_alerts": 0,
        "content_review_alerts": 0,
        "pathway_unopened_alerts": 0,
    }
    open_rows = db.scalars(
        select(Assignment).where(Assignment.status == "assigned", Assignment.due_at.is_not(None))
    ).all()
    for a in open_rows:
        if a.due_at is None or not _patient_active(db, a.patient_id):
            continue
        ref = f"assignment:{a.id}"
        if now < a.due_at <= now + REMINDER_WINDOW:
            if db.scalars(select(Reminder).where(Reminder.kind == "survey", Reminder.ref == ref)).first() is None:
                db.add(Reminder(organization_id=a.organization_id, patient_id=a.patient_id, kind="survey", ref=ref))
                out["reminders"] += 1
        elif a.due_at <= now:
            settings = orgconfig.effective(db, a.organization_id)
            prog = db.scalars(select(SurveyProgress).where(SurveyProgress.assignment_id == a.id)).first()
            answered: list[str] = sorted(json.loads(cipher.decrypt(prog.answers_ciphertext))) if prog else []
            streak = _incomplete_streak(db, a)
            detail = {
                "note": "Started, not completed" if prog else "Not started",
                "answered_items": answered,
                "stop_point": prog.last_item if prog else None,
                "consecutive_incomplete": streak,
            }
            high = streak >= settings.incomplete_survey_flag_threshold
            if safety.raise_alert(
                db,
                org=a.organization_id,
                kind="survey_incomplete_outreach" if high else "survey_incomplete",
                recipient_id=a.provider_id,
                ref=ref,
                patient_id=a.patient_id,
                priority="high" if high else "normal",
                detail=detail,
            ):
                out["incomplete_flags"] += 1
    for r, a in db.execute(
        select(Response, Assignment)
        .join(Assignment, Assignment.id == Response.assignment_id)
        .where(Response.reviewed_at.is_(None))
    ).all():
        hours = orgconfig.effective(db, a.organization_id).unreviewed_alert_hours
        if r.submitted_at + timedelta(hours=hours) <= now and safety.raise_alert(
            db,
            org=a.organization_id,
            kind="unreviewed_patient_data",
            recipient_id=a.provider_id,
            ref=f"response:{r.id}",
            patient_id=a.patient_id,
            detail={"assignment_id": a.id, "hours_unreviewed_threshold": hours},
        ):
            out["unreviewed_alerts"] += 1
    for hr in db.scalars(select(HomeReading).where(HomeReading.reviewed_at.is_(None))).all():
        hours = orgconfig.effective(db, hr.organization_id).unreviewed_alert_hours
        if hr.created_at + timedelta(hours=hours) > now:
            continue
        for staff_id in care_team(db, hr.organization_id, hr.patient_id):
            if safety.raise_alert(
                db,
                org=hr.organization_id,
                kind="unreviewed_patient_data",
                recipient_id=staff_id,
                ref=f"home_reading:{hr.id}",
                patient_id=hr.patient_id,
                detail={"home_reading_id": hr.id, "hours_unreviewed_threshold": hours},
            ):
                out["unreviewed_alerts"] += 1
    out["content_review_alerts"] = content.review_due(db, now)
    out["pathway_unopened_alerts"] = pathway.sweep_unopened(db, now)
    db.commit()
    return out


def main() -> None:  # pragma: no cover - thin CLI wrapper
    from .config import get_settings
    from .db import Database

    s = get_settings()
    cipher = FieldCipher(s.encryption_keys, s.staffmissive_fingerprint_key)
    with Database(s.staffmissive_database_url).SessionLocal() as db:
        print(json.dumps(run_sweeps(db, cipher)))


if __name__ == "__main__":  # pragma: no cover
    main()
