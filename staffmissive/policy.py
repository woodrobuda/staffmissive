"""Least-privilege staff role policy (deny by default).

Roles: provider (clinician), nurse (nurse / care coordinator), front_desk (appointment requests and
contact details only), admin (settings and operations; no patient content unless also clinical).
Orgs may remove capabilities from a role via their configuration but can never add new ones.
"""

from __future__ import annotations

from collections.abc import Callable

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from . import orgconfig
from .auth import Principal, _get_db, get_principal

CLINICAL_ROLES = ("provider", "nurse")

ROLE_CAPABILITIES: dict[str, frozenset[str]] = {
    "provider": frozenset(
        {
            "patients.list",
            "results.read",
            "surveys.assign",
            "messages.read",
            "messages.send",
            "threads.create",
            "content.approve",
            "ai.assist",
        }
    ),
    "nurse": frozenset(
        {"patients.list", "results.read", "messages.read", "messages.send", "threads.create", "ai.assist"}
    ),
    "front_desk": frozenset({"appointments.manage", "contacts.read"}),
    "admin": frozenset({"settings.manage", "audit.verify", "care.manage", "content.pin", "instruments.manage"}),
    "patient": frozenset(),
}

ALL_CAPABILITIES = frozenset().union(*ROLE_CAPABILITIES.values())


def capabilities(role: str, settings: orgconfig.OrgSettings) -> frozenset[str]:
    base = ROLE_CAPABILITIES.get(role, frozenset())
    removed = set(settings.role_restrictions.get(role, []))  # type: ignore[call-overload]
    return base - removed


def require_capability(cap: str) -> Callable[..., Principal]:
    if cap not in ALL_CAPABILITIES:  # programming error, fail at import
        raise ValueError(f"unknown capability {cap}")

    def dependency(p: Principal = Depends(get_principal), db: Session = Depends(_get_db)) -> Principal:
        caps = capabilities(p.role, orgconfig.effective(db, p.organization_id))
        if cap not in caps:
            raise HTTPException(403, "Insufficient role")
        return p

    return dependency
