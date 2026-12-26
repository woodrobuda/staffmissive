"""Synthetic demo data ONLY. Refuses to run in staging/production."""

from __future__ import annotations

import json

from sqlalchemy.orm import Session

from .config import Settings
from .models import CareRelationship, Instrument, InstrumentVersion, Person

DEMO_ISSUER = "https://idp.example.test"


def seed_demo(db: Session, settings: Settings) -> bool:
    if settings.is_production:
        raise RuntimeError("Refusing to seed demo data outside development/test")
    if db.get(Person, "provider-1"):
        return False
    people = [
        Person(
            id="provider-1",
            role="provider",
            organization_id="clinic-1",
            oidc_issuer=DEMO_ISSUER,
            oidc_subject="sub-provider-1",
        ),
        Person(
            id="provider-2",
            role="provider",
            organization_id="clinic-1",
            oidc_issuer=DEMO_ISSUER,
            oidc_subject="sub-provider-2",
        ),
        Person(
            id="patient-1",
            role="patient",
            organization_id="clinic-1",
            oidc_issuer=DEMO_ISSUER,
            oidc_subject="sub-patient-1",
        ),
        Person(
            id="patient-2",
            role="patient",
            organization_id="clinic-1",
            oidc_issuer=DEMO_ISSUER,
            oidc_subject="sub-patient-2",
        ),
        Person(
            id="nurse-1", role="nurse", organization_id="clinic-1", oidc_issuer=DEMO_ISSUER, oidc_subject="sub-nurse-1"
        ),
        Person(
            id="frontdesk-1",
            role="front_desk",
            organization_id="clinic-1",
            oidc_issuer=DEMO_ISSUER,
            oidc_subject="sub-frontdesk-1",
        ),
        Person(
            id="admin-1", role="admin", organization_id="clinic-1", oidc_issuer=DEMO_ISSUER, oidc_subject="sub-admin-1"
        ),
        Person(
            id="provider-9",
            role="provider",
            organization_id="clinic-2",
            oidc_issuer=DEMO_ISSUER,
            oidc_subject="sub-provider-9",
        ),
        Person(
            id="patient-9",
            role="patient",
            organization_id="clinic-2",
            oidc_issuer=DEMO_ISSUER,
            oidc_subject="sub-patient-9",
        ),
        Person(
            id="admin-9", role="admin", organization_id="clinic-2", oidc_issuer=DEMO_ISSUER, oidc_subject="sub-admin-9"
        ),
    ]
    db.add_all(people)
    db.add(Instrument(id="wellbeing-demo", title="Fictional Wellbeing Check-in", current_version=1))
    # Validated instrument structures (item keys and 0-3 ranges only; item wording is supplied by the org).
    for iid, title, scoring, n in (("phq-9", "PHQ-9", "phq9", 9), ("gad-7", "GAD-7", "gad7", 7)):
        db.add(Instrument(id=iid, title=title, current_version=1, scoring=scoring))
        db.flush()
        db.add(
            InstrumentVersion(
                instrument_id=iid,
                version=1,
                questions_json=json.dumps({f"q{i}": {"min": 0, "max": 3} for i in range(1, n + 1)}, sort_keys=True),
            )
        )
    db.flush()  # parents before children (FK order)
    db.add_all(
        [
            CareRelationship(organization_id="clinic-1", provider_id="provider-1", patient_id="patient-1"),
            CareRelationship(organization_id="clinic-1", provider_id="provider-2", patient_id="patient-2"),
            CareRelationship(organization_id="clinic-2", provider_id="provider-9", patient_id="patient-9"),
            InstrumentVersion(
                instrument_id="wellbeing-demo",
                version=1,
                questions_json=json.dumps({"q1": {"min": 0, "max": 4}, "q2": {"min": 0, "max": 4}}),
            ),
        ]
    )
    db.commit()
    return True
