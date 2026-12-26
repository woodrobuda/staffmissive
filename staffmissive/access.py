"""Shared object-level access helpers (org + role + active care relationship)."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import CareRelationship, Person


def active_relationship(db: Session, org: str, provider_id: str, patient_id: str) -> CareRelationship | None:
    return db.scalars(
        select(CareRelationship).where(
            CareRelationship.organization_id == org,
            CareRelationship.provider_id == provider_id,
            CareRelationship.patient_id == patient_id,
            CareRelationship.active.is_(True),
        )
    ).first()


def org_person(db: Session, org: str, person_id: str, role: str | tuple[str, ...]) -> Person | None:
    roles = (role,) if isinstance(role, str) else role
    person = db.get(Person, person_id)
    if not person or not person.is_active or person.organization_id != org or person.role not in roles:
        return None
    return person


def care_team(db: Session, org: str, patient_id: str) -> list[str]:
    """Active clinical staff with an active relationship to the patient."""
    return list(
        db.scalars(
            select(CareRelationship.provider_id).where(
                CareRelationship.organization_id == org,
                CareRelationship.patient_id == patient_id,
                CareRelationship.active.is_(True),
            )
        ).all()
    )
