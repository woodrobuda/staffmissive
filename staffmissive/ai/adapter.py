# Copyright 2026 Roy Woods
"""staffmissive adapter for the read-only AI layer.

staffmissive holds patient-reported data, so this adapter is deliberately narrow:

* Only staff can use it. Tokens are staffmissive's own OIDC tokens, resolved to an active, provisioned person
  exactly as the API does; patients are refused. Roles with ``results.read`` (provider, nurse) map to analyst,
  other staff (front desk, admin) to viewer.
* Every tool is scoped to the caller's organization and to the app's capability model (org restrictions
  apply). Patient-level tools also require an active care relationship with the caller (no break-glass).
* Only workflow state is returned (statuses, dates, counts). Never message or subject text, survey answers or
  scores, home-reading values, feedback, attachments or break-glass reasons; nothing is decrypted.
* Sessions are read-only (PostgreSQL ``postgresql_readonly``, SQLite ``PRAGMA query_only``) and always rolled
  back, so AI reads do not append to the app's audit chain; the AI audit log records them instead.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from functools import partial
from typing import Any

from fastapi import HTTPException
from sqlalchemy import Engine, create_engine, event, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from staffmissive import orgconfig
from staffmissive.access import active_relationship
from staffmissive.auth import JWKSCache, JwksFetcher, TokenValidator, http_fetch_jwks
from staffmissive.config import Settings, get_settings
from staffmissive.models import (
    AppointmentRequest,
    Assignment,
    CareAlert,
    CareRelationship,
    ContentAssignment,
    HomeReading,
    Instrument,
    InstrumentVersion,
    Person,
    Response,
)
from staffmissive.policy import capabilities

from .killswitch import require_enabled
from .runtime import AdapterSpec, Runtime, build_runtime
from .security import PrincipalResolver
from .tools import Principal, Tool

LIMIT = {"type": "integer", "minimum": 1, "maximum": 100, "default": 25}
PERSON_ID = {"type": "string", "minLength": 1, "maxLength": 80}
PREFIX = "ct:"
SYSTEM_PROMPT = """\
Application: staffmissive, a provider/patient collaboration platform (survey assignments, patient-reported \
results, care alerts, appointment callback requests, secure messages). You only see workflow state for the \
caller's own organization and care relationships: statuses, dates and counts. You never see message text, \
survey answers or scores, home-reading values or attachments, and you cannot assign, review, acknowledge, send, \
book or change anything. Do not give clinical advice; point staff to the record in staffmissive. Use propose_change \
to suggest a follow-up for a human to do.
"""
HOW_TO_APPLY = (
    "A staff member with the right capability does it in staffmissive (for example reviews the response, "
    "acknowledges the alert or handles the callback request). Nothing was changed by the AI."
)


def readonly_engine(url: str) -> Engine:
    if url.startswith("sqlite"):
        engine = create_engine(url, connect_args={"check_same_thread": False})

        @event.listens_for(engine, "connect")
        def _query_only(dbapi_conn: Any, _record: Any) -> None:
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA query_only=ON")
            cur.close()

        return engine
    if url.startswith("postgresql"):
        return create_engine(url, pool_pre_ping=True).execution_options(postgresql_readonly=True)
    raise ValueError("STAFFMISSIVE_AI_DATABASE_URL must be a sqlite or postgresql URL")


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


class StaffmissiveTools:
    def __init__(self, engine: Engine, clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self.engine = engine
        self.clock = clock

    @contextmanager
    def session(self) -> Iterator[Session]:
        db = Session(self.engine, autoflush=False)
        try:
            yield db
        except SQLAlchemyError as exc:
            raise LookupError("database query failed") from exc
        finally:
            db.rollback()
            db.close()

    @staticmethod
    def _staff(db: Session, principal: Principal, capability: str | None = None) -> Person:
        if not principal.id.startswith(PREFIX):
            raise PermissionError("this tool needs a staffmissive staff identity")
        person = db.get(Person, principal.id[len(PREFIX) :])
        if person is None or not person.is_active or person.role == "patient":
            raise PermissionError("not an active staffmissive staff member")
        caps = capabilities(person.role, orgconfig.effective(db, person.organization_id))
        if capability and capability not in caps:
            raise PermissionError("insufficient staffmissive capability")
        return person

    def _patient(self, db: Session, staff: Person, patient_id: str) -> Person:
        patient = db.get(Person, patient_id)
        if (
            patient is None
            or patient.role != "patient"
            or patient.organization_id != staff.organization_id
            or active_relationship(db, staff.organization_id, staff.id, patient.id) is None
        ):
            raise LookupError("no active care relationship with that patient")
        return patient

    @staticmethod
    def _grouped(db: Session, column: Any, *where: Any) -> dict[str, int]:
        rows = db.execute(select(column, func.count()).where(*where).group_by(column)).all()
        return {str(k): int(v) for k, v in rows}

    def org_overview(self, _args: dict[str, Any], principal: Principal) -> dict[str, Any]:
        with self.session() as db:
            staff = self._staff(db, principal)
            org = staff.organization_id
            unreviewed = (
                select(func.count())
                .select_from(Response)
                .join(Assignment, Assignment.id == Response.assignment_id)
                .where(Assignment.organization_id == org, Response.reviewed_at.is_(None))
            )
            return {
                "organization_id": org,
                "patients_by_care_status": self._grouped(
                    db, Person.care_status, Person.organization_id == org, Person.role == "patient"
                ),
                "active_care_relationships": db.scalar(
                    select(func.count()).where(
                        CareRelationship.organization_id == org, CareRelationship.active.is_(True)
                    )
                ),
                "assignments_by_status": self._grouped(db, Assignment.status, Assignment.organization_id == org),
                "responses_not_reviewed": db.scalar(unreviewed),
                "open_care_alerts_by_priority": self._grouped(
                    db, CareAlert.priority, CareAlert.organization_id == org, CareAlert.acknowledged_at.is_(None)
                ),
                "open_appointment_requests": db.scalar(
                    select(func.count()).where(
                        AppointmentRequest.organization_id == org, AppointmentRequest.status == "open"
                    )
                ),
                "home_readings_not_reviewed": db.scalar(
                    select(func.count()).where(HomeReading.organization_id == org, HomeReading.reviewed_at.is_(None))
                ),
            }

    def instrument_catalog(self, _args: dict[str, Any]) -> list[dict[str, Any]]:
        with self.session() as db:
            versions = func.count(InstrumentVersion.id)
            rows = db.execute(
                select(Instrument, versions)
                .join(InstrumentVersion, InstrumentVersion.instrument_id == Instrument.id, isouter=True)
                .group_by(Instrument.id)
                .order_by(Instrument.id)
                .limit(200)
            ).all()
            return [
                {
                    "id": i.id,
                    "title": i.title,
                    "current_version": i.current_version,
                    "versions": int(n),
                    "scoring": i.scoring,
                    "active": i.active,
                }
                for i, n in rows
            ]

    def callback_queue(self, args: dict[str, Any], principal: Principal) -> list[dict[str, Any]]:
        with self.session() as db:
            staff = self._staff(db, principal, "appointments.manage")
            rows = db.scalars(
                select(AppointmentRequest)
                .where(AppointmentRequest.organization_id == staff.organization_id, AppointmentRequest.status == "open")
                .order_by(AppointmentRequest.id)
                .limit(args["limit"])
            ).all()
            return [
                {
                    "id": r.id,
                    "patient_id": r.patient_id,
                    "preferred_window": r.preferred_window,
                    "created_at": _iso(r.created_at),
                }
                for r in rows
            ]

    def my_worklist(self, args: dict[str, Any], principal: Principal) -> dict[str, Any]:
        now = self.clock()
        with self.session() as db:
            staff = self._staff(db, principal, "results.read")
            alerts = db.scalars(
                select(CareAlert)
                .where(CareAlert.recipient_id == staff.id, CareAlert.acknowledged_at.is_(None))
                .order_by(CareAlert.created_at)
                .limit(args["limit"])
            ).all()
            patients = db.scalars(
                select(CareRelationship.patient_id)
                .where(
                    CareRelationship.organization_id == staff.organization_id,
                    CareRelationship.provider_id == staff.id,
                    CareRelationship.active.is_(True),
                )
                .order_by(CareRelationship.patient_id)
                .limit(args["limit"])
            ).all()
            return {
                "open_alerts": [
                    {
                        "id": a.id,
                        "kind": a.kind,
                        "priority": a.priority,
                        "patient_id": a.patient_id,
                        "created_at": _iso(a.created_at),
                    }
                    for a in alerts
                ],
                "patients": [self._patient_counts(db, staff, pid, now) for pid in patients],
            }

    @staticmethod
    def _patient_counts(db: Session, staff: Person, patient_id: str, now: datetime) -> dict[str, Any]:
        mine = (Assignment.organization_id == staff.organization_id, Assignment.patient_id == patient_id)
        open_ = (*mine, Assignment.status == "assigned")
        return {
            "patient_id": patient_id,
            "open_assignments": db.scalar(select(func.count()).where(*open_)),
            "overdue_assignments": db.scalar(select(func.count()).where(*open_, Assignment.due_at < now)),
            "responses_not_reviewed": db.scalar(
                select(func.count())
                .select_from(Response)
                .join(Assignment, Assignment.id == Response.assignment_id)
                .where(*mine, Response.reviewed_at.is_(None))
            ),
            "home_readings_not_reviewed": db.scalar(
                select(func.count()).where(HomeReading.patient_id == patient_id, HomeReading.reviewed_at.is_(None))
            ),
        }

    def patient_status(self, args: dict[str, Any], principal: Principal) -> dict[str, Any]:
        with self.session() as db:
            staff = self._staff(db, principal, "results.read")
            patient = self._patient(db, staff, args["patient_id"])
            rows = db.execute(
                select(Assignment, Response.submitted_at, Response.reviewed_at)
                .join(Response, Response.assignment_id == Assignment.id, isouter=True)
                .where(Assignment.organization_id == staff.organization_id, Assignment.patient_id == patient.id)
                .order_by(Assignment.created_at.desc())
                .limit(50)
            ).all()
            requests = db.scalars(
                select(AppointmentRequest)
                .where(AppointmentRequest.patient_id == patient.id, AppointmentRequest.status == "open")
                .limit(20)
            ).all()
            content = db.scalars(
                select(ContentAssignment.slug).where(ContentAssignment.patient_id == patient.id).limit(50)
            ).all()
            return {
                "patient_id": patient.id,
                "care_status": patient.care_status,
                "assignments": [
                    {
                        "id": a.id,
                        "instrument_id": a.instrument_id,
                        "instrument_version": a.instrument_version,
                        "status": a.status,
                        "due_at": _iso(a.due_at),
                        "submitted_at": _iso(submitted),
                        "reviewed": reviewed is not None,
                    }
                    for a, submitted, reviewed in rows
                ],
                "open_callback_requests": [
                    {"preferred_window": r.preferred_window, "created_at": _iso(r.created_at)} for r in requests
                ],
                "assigned_content": list(content),
            }

    def tools(self) -> list[Tool]:
        obj = "object"
        none: dict[str, Any] = {"type": obj, "properties": {}, "additionalProperties": False}
        limit_only = {"type": obj, "properties": {"limit": LIMIT}, "additionalProperties": False}
        return [
            Tool(
                "org_overview",
                "Aggregate workload for your organization (counts only).",
                self.org_overview,
                none,
                principal_aware=True,
            ),
            Tool(
                "instrument_catalog",
                "Survey instruments: title, versions, scoring profile, active.",
                self.instrument_catalog,
                none,
            ),
            Tool(
                "callback_queue",
                "Open appointment callback requests in your organization (front desk).",
                self.callback_queue,
                limit_only,
                principal_aware=True,
            ),
            Tool(
                "my_worklist",
                "Your open care alerts and, per patient in your care, open/overdue assignments "
                "and unreviewed results (counts only).",
                self.my_worklist,
                limit_only,
                min_role="analyst",
                principal_aware=True,
            ),
            Tool(
                "patient_status",
                "Workflow state for one patient in your care: assignments (status, due, "
                "submitted, reviewed), open callback requests, assigned content. No answers or scores.",
                self.patient_status,
                {
                    "type": obj,
                    "properties": {"patient_id": PERSON_ID},
                    "required": ["patient_id"],
                    "additionalProperties": False,
                },
                min_role="analyst",
                principal_aware=True,
            ),
        ]


def oidc_resolver(
    engine: Engine, settings: Settings, jwks_fetcher: JwksFetcher | None = None
) -> PrincipalResolver | None:
    """staffmissive OIDC tokens -> staff principal (results.read -> analyst, other staff -> viewer)."""
    if not (
        settings.staffmissive_oidc_issuer
        and settings.staffmissive_oidc_audience
        and settings.staffmissive_oidc_jwks_url
    ):
        return None
    fetcher = jwks_fetcher or partial(http_fetch_jwks, max_bytes=settings.staffmissive_jwks_max_response_bytes)
    validator = TokenValidator(
        settings, JWKSCache(settings.staffmissive_oidc_jwks_url, settings.staffmissive_jwks_cache_seconds, fetcher)
    )

    def resolve(token: str, channel: str) -> Principal | None:
        if not token or len(token) > 8192:
            return None
        try:
            claims = validator.validate(token)
        except HTTPException:
            return None
        with Session(engine) as db:
            person = db.scalars(
                select(Person).where(Person.oidc_issuer == claims["iss"], Person.oidc_subject == claims["sub"])
            ).first()
            if person is None or not person.is_active or person.role == "patient":
                return None
            hinted = claims.get("org_id")
            if hinted is not None and hinted != person.organization_id:
                return None
            caps = capabilities(person.role, orgconfig.effective(db, person.organization_id))
            principal_id = f"{PREFIX}{person.id}"
            db.rollback()
        return Principal(principal_id, "analyst" if "results.read" in caps else "viewer", channel)

    return resolve


def build(
    env: Mapping[str, str] | None = None,
    settings: Settings | None = None,
    jwks_fetcher: JwksFetcher | None = None,
) -> Runtime:
    source_env = dict(os.environ if env is None else env)
    require_enabled(source_env)  # kill switch: nothing (database, auth, model) is touched while AI is off
    s = settings or get_settings()
    engine = readonly_engine(source_env.get("STAFFMISSIVE_AI_DATABASE_URL") or s.staffmissive_database_url)
    spec = AdapterSpec(
        app_name="staffmissive",
        tools=StaffmissiveTools(engine).tools(),
        system_prompt=SYSTEM_PROMPT,
        how_to_apply=HOW_TO_APPLY,
        extra_sensitive_keys=("oidc_subject", "detail_json", "answers", "body", "subject", "value", "reason"),
        principal_resolver=oidc_resolver(engine, s, jwks_fetcher),
    )
    return build_runtime(spec, source_env)
