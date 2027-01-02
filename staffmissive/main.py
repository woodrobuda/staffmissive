from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager
from functools import partial
from typing import Annotated, Any

import httpx
from fastapi import Depends, FastAPI, HTTPException, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import audit, content, orgconfig, presend, safety, staff_ai_routes, staff_assist, surveys
from .access import active_relationship, org_person
from .auth import (
    JWKSCache,
    JwksFetcher,
    Principal,
    TokenValidator,
    get_principal,
    http_fetch_jwks,
    reject_delegated,
    require_role,
)
from .channel import adapter_from_settings
from .config import Settings, get_settings
from .crypto import FieldCipher
from .db import Database, utcnow
from .features import router as features_router
from .guidopress_client import GuidopressClient, GuidopressError
from .logging_config import configure_logging
from .middleware import BodySizeLimitMiddleware, RateLimitMiddleware, SecurityHeadersMiddleware
from .models import (
    Assignment,
    CareAlert,
    CareRelationship,
    ContentPin,
    ContentPinProposal,
    Instrument,
    InstrumentVersion,
    Message,
    MessageThread,
    OrgConfiguration,
    PatientNotice,
    Person,
    Response,
    SurveyProgress,
)
from .pathway_routes import router as pathway_router
from .policy import CLINICAL_ROLES, capabilities, require_capability
from .sanitize import clean_text, escape_for_output
from .schemas import (
    AssignmentCreate,
    AssignmentOut,
    CareRelationshipCreate,
    CareStatusUpdate,
    ContentPinCreate,
    DeprovisionRequest,
    InstrumentVersionCreate,
    MessageCreate,
    MessageOut,
    OrgConfigAccept,
    ProgressSave,
    ResponseCreate,
    ThreadCreate,
    ThreadOut,
)
from .seed import seed_demo

log = logging.getLogger("staffmissive")
VERSION = "1.0.0"
NOTICE = "Fictional demonstration score; synthetic data only; not for clinical use."
IntId = Annotated[int, Path(ge=1, le=2**31 - 1)]
StrId = Annotated[str, Path(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9._:-]+$")]


def _get_db(request: Request) -> Iterator[Session]:
    yield from request.app.state.db.session()


def _cipher(request: Request) -> FieldCipher:
    c: FieldCipher = request.app.state.cipher
    return c


DB = Annotated[Session, Depends(_get_db)]
Cipher = Annotated[FieldCipher, Depends(_cipher)]
Patient = Annotated[Principal, Depends(require_role("patient"))]
Admin = Annotated[Principal, Depends(require_role("admin"))]
PatientLister = Annotated[Principal, Depends(require_capability("patients.list"))]
SurveyAssigner = Annotated[Principal, Depends(require_capability("surveys.assign"))]
ResultReader = Annotated[Principal, Depends(require_capability("results.read"))]
ThreadCreator = Annotated[Principal, Depends(require_capability("threads.create"))]
CareManager = Annotated[Principal, Depends(require_capability("care.manage"))]
SettingsManager = Annotated[Principal, Depends(require_capability("settings.manage"))]
AuditVerifier = Annotated[Principal, Depends(require_capability("audit.verify"))]
ContentPinner = Annotated[Principal, Depends(require_capability("content.pin"))]
ContentApprover = Annotated[Principal, Depends(require_capability("content.approve"))]
InstrumentManager = Annotated[Principal, Depends(require_capability("instruments.manage"))]
AnyUser = Annotated[Principal, Depends(get_principal)]


# ---------------------------------------------------------------- authorization helpers
def authorized_thread(db: Session, p: Principal, thread_id: int) -> MessageThread:
    """Org match + caller is a participant + relationship still active. 404 on any failure (no oracle)."""
    t = db.get(MessageThread, thread_id)
    staff_ok = p.role in CLINICAL_ROLES and "messages.read" in capabilities(
        p.role, orgconfig.effective(db, p.organization_id)
    )
    ok = (
        t is not None
        and (staff_ok or p.role == "patient")
        and t.organization_id == p.organization_id
        and ((staff_ok and t.provider_id == p.id) or (p.role == "patient" and t.patient_id == p.id))
        and active_relationship(db, t.organization_id, t.provider_id, t.patient_id) is not None
    )
    if not ok or t is None:
        audit.record_denied(
            db, org=p.organization_id, actor=p.id, action="thread.access", rtype="thread", rid=thread_id
        )
        raise HTTPException(404, "Thread not found")
    return t


def _assignment_out(a: Assignment, replay: bool = False) -> AssignmentOut:
    return AssignmentOut(
        id=a.id,
        instrument_id=a.instrument_id,
        instrument_version=a.instrument_version,
        status=a.status,
        due_at=a.due_at,
        idempotent_replay=replay,
    )


def _canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


# ---------------------------------------------------------------- app factory
def create_app(
    settings: Settings | None = None,
    *,
    jwks_fetcher: JwksFetcher | None = None,
    guidopress_transport: httpx.BaseTransport | None = None,
    malware_scanner: Callable[[bytes], bool] | None = None,
    ai_provider: staff_assist.Provider | None = None,
    channel_adapter: Any | None = None,
) -> FastAPI:
    s = settings or get_settings()
    s.validate_for_startup()  # fail closed before anything else
    configure_logging()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        (log.warning if s.staffmissive_ai_enabled else log.info)(staff_assist.status_log_line(s))
        if s.staffmissive_seed_demo_data:
            with app.state.db.SessionLocal() as session:
                seed_demo(session, s)
        yield
        app.state.db.engine.dispose()

    app = FastAPI(
        title="staffmissive API",
        version=VERSION,
        lifespan=lifespan,
        debug=False,
        description="Synthetic-data provider/patient collaboration platform.\n\n"
        + (
            f"**AI features: ENABLED (staff-side only, {s.staffmissive_ai_provider})** when the org also enables "
            f"`ai_staff_assist`. AI output is labelled '{staff_assist.AI_LABEL}' and is never sent automatically."
            if s.staffmissive_ai_enabled
            else "AI features: disabled (opt-in via STAFFMISSIVE_AI_ENABLED + org feature ai_staff_assist)."
        ),
        docs_url=None if s.is_production else "/docs",
        redoc_url=None,
        openapi_url=None if s.is_production else "/openapi.json",
    )
    app.state.settings = s
    app.state.db = Database(s.staffmissive_database_url)
    if s.encryption_keys:
        app.state.cipher = FieldCipher(s.encryption_keys, s.staffmissive_fingerprint_key)
    else:
        app.state.cipher = FieldCipher.ephemeral()
    app.state.token_validator = None
    # Attachments fail closed: without a scanner hook, uploads are refused even if the org enables them.
    app.state.malware_scanner = malware_scanner
    app.state.ai_provider = ai_provider  # None = built from settings on use (only when AI is enabled)
    app.state.channel_adapter = channel_adapter or adapter_from_settings(
        enabled=s.staffmissive_external_patient_channel,
        credential=s.staffmissive_external_patient_channel_credential,
    )
    if s.staffmissive_oidc_issuer and s.staffmissive_oidc_audience and s.staffmissive_oidc_jwks_url:
        app.state.token_validator = TokenValidator(
            s,
            JWKSCache(
                s.staffmissive_oidc_jwks_url,
                s.staffmissive_jwks_cache_seconds,
                jwks_fetcher or partial(http_fetch_jwks, max_bytes=s.staffmissive_jwks_max_response_bytes),
            ),
        )
    app.state.guidopress = (
        GuidopressClient(
            s.staffmissive_guidopress_base_url,
            s.staffmissive_guidopress_timeout_seconds,
            transport=guidopress_transport,
            max_response_bytes=s.staffmissive_guidopress_max_response_bytes,
        )
        if s.staffmissive_guidopress_base_url
        else None
    )

    # Middleware (last added = outermost)
    if s.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=s.cors_origins,
            allow_credentials=False,
            allow_methods=["GET", "POST"],
            allow_headers=["Authorization", "Content-Type"],
            max_age=600,
        )
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=s.staffmissive_max_body_bytes)
    app.add_middleware(
        RateLimitMiddleware,
        per_minute=s.staffmissive_rate_limit_per_minute,
        trust_forwarded_for=s.staffmissive_trust_forwarded_for,
        trusted_proxy_hops=s.staffmissive_trusted_proxy_hops,
    )
    app.add_middleware(SecurityHeadersMiddleware)

    @app.middleware("http")
    async def emergency_notice_header(request: Request, call_next: Any) -> Any:
        # Locked minimum (crisis handoff): every patient-facing messaging/survey response carries the notice.
        response = await call_next(request)
        if request.url.path.startswith(("/messages", "/patient", "/assignments")):
            response.headers["X-Emergency-Notice"] = orgconfig.EMERGENCY_NOTICE
        return response

    @app.exception_handler(StarletteHTTPException)
    async def http_exc(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_exc(_: Request, exc: RequestValidationError) -> JSONResponse:
        # Do not echo submitted values (may contain PHI); return locations and types only.
        errs = [{"loc": e.get("loc"), "type": e.get("type")} for e in exc.errors()]
        return JSONResponse({"detail": "Validation failed", "errors": errs}, status_code=422)

    @app.exception_handler(Exception)
    async def unhandled(_: Request, exc: Exception) -> JSONResponse:
        log.error("unhandled_error", exc_info=(type(exc), exc, None))
        return JSONResponse({"detail": "Internal server error"}, status_code=500)

    # ------------------------------------------------------------ ops
    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": VERSION}

    @app.get("/ready")
    def ready(db: DB) -> dict[str, str]:
        db.execute(text("SELECT 1"))
        return {"status": "ready"}

    # ------------------------------------------------------------ provider
    @app.get("/provider/patients")
    def provider_patients(db: DB, p: PatientLister) -> list[dict[str, str]]:
        rows = db.scalars(
            select(Person)
            .join(CareRelationship, CareRelationship.patient_id == Person.id)
            .where(
                CareRelationship.provider_id == p.id,
                CareRelationship.active.is_(True),
                CareRelationship.organization_id == p.organization_id,
                Person.organization_id == p.organization_id,
                Person.is_active.is_(True),
            )
        ).all()
        audit.record(db, org=p.organization_id, actor=p.id, action="patients.list", rtype="person", rid=p.id)
        db.commit()
        return [{"id": x.id, "organization_id": x.organization_id} for x in rows]

    @app.post("/surveys/{instrument_id}/assignments", response_model=AssignmentOut)
    def assign(instrument_id: StrId, payload: AssignmentCreate, db: DB, p: SurveyAssigner) -> AssignmentOut:
        instrument = db.get(Instrument, instrument_id)
        patient = org_person(db, p.organization_id, payload.patient_id, "patient")
        if not patient or not active_relationship(db, p.organization_id, p.id, patient.id):
            audit.record_denied(
                db,
                org=p.organization_id,
                actor=p.id,
                action="assignment.create",
                rtype="patient",
                rid=payload.patient_id,
            )
            raise HTTPException(404, "Patient not found")
        if not instrument or not instrument.active:
            raise HTTPException(404, "Instrument not found")
        if patient.care_status != "active":
            raise HTTPException(409, f"Patient is {patient.care_status}; surveys are stopped")
        if payload.due_at is not None and payload.due_at <= utcnow():
            raise HTTPException(422, "due_at must be in the future")
        fp = hashlib.sha256(
            _canonical(
                {
                    "patient": patient.id,
                    "instrument": instrument.id,
                    "due": payload.due_at.isoformat() if payload.due_at else None,
                }
            ).encode()
        ).hexdigest()

        def replay() -> AssignmentOut | None:
            old = db.scalars(
                select(Assignment).where(
                    Assignment.provider_id == p.id, Assignment.idempotency_key == payload.idempotency_key
                )
            ).first()
            if old is None:
                return None
            if old.request_fingerprint != fp:
                raise HTTPException(409, "Idempotency key reused with a different request")
            return _assignment_out(old, replay=True)

        if (prev := replay()) is not None:
            return prev
        row = Assignment(
            organization_id=p.organization_id,
            provider_id=p.id,
            patient_id=patient.id,
            instrument_id=instrument.id,
            instrument_version=instrument.current_version,
            idempotency_key=payload.idempotency_key,
            request_fingerprint=fp,
            due_at=payload.due_at,
        )
        db.add(row)
        try:
            db.flush()
            audit.record(
                db, org=p.organization_id, actor=p.id, action="assignment.create", rtype="assignment", rid=row.id
            )
            db.commit()
        except IntegrityError:
            db.rollback()  # lost a race with a concurrent identical request
            if (prev := replay()) is not None:
                return prev
            raise
        return _assignment_out(row)

    @app.post("/provider/assignments/{assignment_id}/cancel", response_model=AssignmentOut)
    def cancel_assignment(assignment_id: IntId, db: DB, p: SurveyAssigner) -> AssignmentOut:
        a = db.get(Assignment, assignment_id)
        if not a or a.provider_id != p.id or a.organization_id != p.organization_id:
            raise HTTPException(404, "Assignment not found")
        if a.status != "assigned":
            raise HTTPException(409, f"Cannot cancel an assignment in status '{a.status}'")
        a.status = "cancelled"
        audit.record(db, org=p.organization_id, actor=p.id, action="assignment.cancel", rtype="assignment", rid=a.id)
        db.commit()
        return _assignment_out(a)

    @app.get("/provider/assignments/{assignment_id}/result")
    def get_result(assignment_id: IntId, db: DB, p: ResultReader) -> dict[str, Any]:
        a = db.get(Assignment, assignment_id)
        if (
            not a
            or a.provider_id != p.id
            or a.organization_id != p.organization_id
            or not active_relationship(db, p.organization_id, p.id, a.patient_id)
        ):
            audit.record_denied(
                db, org=p.organization_id, actor=p.id, action="result.read", rtype="assignment", rid=assignment_id
            )
            raise HTTPException(404, "Result not found")
        r = db.scalars(select(Response).where(Response.assignment_id == a.id)).first()
        if not r:
            raise HTTPException(404, "Result not available")
        first_review = r.reviewed_at is None
        if first_review:
            r.reviewed_by, r.reviewed_at = p.id, utcnow()
        audit.record(db, org=p.organization_id, actor=p.id, action="result.read", rtype="response", rid=r.id)
        db.commit()
        return {
            "review_status": "patient-reported, not reviewed" if first_review else "reviewed",
            "reviewed_by": r.reviewed_by,
            "assignment_id": a.id,
            "patient_id": a.patient_id,
            "instrument_version": a.instrument_version,
            "score": r.demo_score,
            "answers_fingerprint": r.answers_fingerprint,
            "submitted_at": r.submitted_at.isoformat(),
            "notice": NOTICE,
        }

    # ------------------------------------------------------------ patient
    @app.get("/patient/assignments", response_model=list[AssignmentOut])
    def patient_assignments(
        db: DB, p: Patient, limit: Annotated[int, Query(ge=1, le=200)] = 50, offset: Annotated[int, Query(ge=0)] = 0
    ) -> list[AssignmentOut]:
        rows = db.scalars(
            select(Assignment)
            .where(Assignment.patient_id == p.id, Assignment.organization_id == p.organization_id)
            .order_by(Assignment.id)
            .limit(limit)
            .offset(offset)
        ).all()
        return [_assignment_out(r) for r in rows]

    def _patient_assignment(db: Session, p: Principal, assignment_id: int) -> Assignment:
        a = db.get(Assignment, assignment_id)
        if (
            not a
            or a.patient_id != p.id
            or a.organization_id != p.organization_id
            or not active_relationship(db, p.organization_id, a.provider_id, p.id)
        ):
            audit.record_denied(
                db, org=p.organization_id, actor=p.id, action="assignment.access", rtype="assignment", rid=assignment_id
            )
            raise HTTPException(404, "Assignment not found")
        return a

    def _pinned_questions(db: Session, a: Assignment) -> dict[str, dict[str, int]]:
        iv = db.scalars(
            select(InstrumentVersion).where(
                InstrumentVersion.instrument_id == a.instrument_id, InstrumentVersion.version == a.instrument_version
            )
        ).first()
        if iv is None:
            raise HTTPException(409, "Pinned instrument version missing")
        q: dict[str, dict[str, int]] = json.loads(iv.questions_json)
        return q

    @app.get("/patient/assignments/{assignment_id}")
    def patient_assignment(assignment_id: IntId, db: DB, p: Patient) -> dict[str, Any]:
        a = _patient_assignment(db, p, assignment_id)
        questions = _pinned_questions(db, a)
        audit.record(db, org=p.organization_id, actor=p.id, action="assignment.read", rtype="assignment", rid=a.id)
        db.commit()
        return {**_assignment_out(a).model_dump(mode="json"), "questions": questions}

    @app.post("/assignments/{assignment_id}/responses")
    def submit_response(
        assignment_id: IntId, payload: ResponseCreate, db: DB, p: Patient, cipher: Cipher
    ) -> dict[str, Any]:
        a = _patient_assignment(db, p, assignment_id)
        canonical = _canonical(payload.answers)
        fp = cipher.fingerprint(f"{a.id}:{canonical}")

        def replay() -> dict[str, Any] | None:
            ex = db.scalars(select(Response).where(Response.assignment_id == a.id)).first()
            if ex is None:
                return None
            if ex.answers_fingerprint != fp:
                raise HTTPException(409, "A different response was already submitted")
            return {"id": ex.id, "score": ex.demo_score, "idempotent_replay": True, "notice": NOTICE}

        if (prev := replay()) is not None:
            return prev
        if a.status != "assigned":
            raise HTTPException(409, f"Assignment is {a.status}")
        if a.due_at is not None and utcnow() > a.due_at:
            raise HTTPException(409, "Assignment is past due")
        questions = _pinned_questions(db, a)
        if set(payload.answers) != set(questions):
            raise HTTPException(422, "Answer set does not match the pinned instrument version")
        for key, value in payload.answers.items():
            spec = questions[key]
            if not (spec["min"] <= value <= spec["max"]):
                raise HTTPException(422, f"Answer out of range for {key}")
        score = sum(payload.answers.values())
        instrument = db.get(Instrument, a.instrument_id)
        profile = surveys.PROFILES.get(instrument.scoring or "") if instrument else None
        crisis = surveys.self_harm_positive(profile, payload.answers)
        row = Response(
            assignment_id=a.id, answers_ciphertext=cipher.encrypt(canonical), answers_fingerprint=fp, demo_score=score
        )
        db.add(row)
        a.status = "completed"
        try:
            db.flush()
            audit.record(db, org=p.organization_id, actor=p.id, action="response.submit", rtype="assignment", rid=a.id)
            if crisis:
                safety.self_harm_alert(db, a, actor=p.id)
            db.commit()
        except IntegrityError:
            db.rollback()
            if (prev := replay()) is not None:
                return prev
            raise
        out: dict[str, Any] = {"id": row.id, "idempotent_replay": False}
        if profile is None:
            out.update(score=score, notice=NOTICE)
        else:
            # Validated instruments: scores are for the care team; patients are not given an interpretation.
            out["notice"] = "Thank you. Your care team will review your answers."
        if crisis:
            out["crisis"] = surveys.CRISIS_RESPONSE
        return out

    @app.post("/assignments/{assignment_id}/progress")
    def save_progress(
        assignment_id: IntId, payload: ProgressSave, db: DB, p: Patient, cipher: Cipher
    ) -> dict[str, Any]:
        a = _patient_assignment(db, p, assignment_id)
        if a.status != "assigned":
            raise HTTPException(409, f"Assignment is {a.status}")
        questions = _pinned_questions(db, a)
        if not set(payload.answers) <= set(questions):
            raise HTTPException(422, "Unknown question key")
        for key, value in payload.answers.items():
            if not (questions[key]["min"] <= value <= questions[key]["max"]):
                raise HTTPException(422, f"Answer out of range for {key}")
        prog = db.scalars(select(SurveyProgress).where(SurveyProgress.assignment_id == a.id)).first()
        merged: dict[str, int] = json.loads(cipher.decrypt(prog.answers_ciphertext)) if prog else {}
        merged.update(payload.answers)
        if prog is None:
            prog = SurveyProgress(assignment_id=a.id, answers_ciphertext=b"", answered_count=0)
            db.add(prog)
        prog.answers_ciphertext = cipher.encrypt(_canonical(merged))
        prog.answered_count = len(merged)
        prog.last_item = payload.last_item
        prog.updated_at = utcnow()
        db.flush()
        audit.record(db, org=p.organization_id, actor=p.id, action="response.progress", rtype="assignment", rid=a.id)
        instrument = db.get(Instrument, a.instrument_id)
        profile = surveys.PROFILES.get(instrument.scoring or "") if instrument else None
        crisis = surveys.self_harm_positive(profile, merged)
        if crisis:
            safety.self_harm_alert(db, a, actor=p.id)
        db.commit()
        out: dict[str, Any] = {"assignment_id": a.id, "answered": prog.answered_count, "total": len(questions)}
        if crisis:
            out["crisis"] = surveys.CRISIS_RESPONSE
        return out

    # ------------------------------------------------------------ messaging
    @app.post("/messages/threads", response_model=ThreadOut)
    def create_thread(payload: ThreadCreate, db: DB, p: ThreadCreator, cipher: Cipher) -> ThreadOut:
        reject_delegated(p)
        patient = org_person(db, p.organization_id, payload.patient_id, "patient")
        if not patient or not active_relationship(db, p.organization_id, p.id, patient.id):
            audit.record_denied(
                db, org=p.organization_id, actor=p.id, action="thread.create", rtype="patient", rid=payload.patient_id
            )
            raise HTTPException(404, "Patient not found")
        safety.ensure_outbound_allowed(
            db, org=p.organization_id, actor=p.id, patient_id=patient.id, rtype="patient", rid=patient.id
        )
        subject, body = clean_text(payload.subject), clean_text(payload.body)
        if not subject or not body:
            raise HTTPException(422, "Subject and body cannot be blank")
        t = MessageThread(
            organization_id=p.organization_id,
            provider_id=p.id,
            patient_id=patient.id,
            subject_ciphertext=cipher.encrypt(subject),
        )
        db.add(t)
        db.flush()
        db.add(Message(thread_id=t.id, sender_id=p.id, body_ciphertext=cipher.encrypt(body)))
        audit.record(db, org=p.organization_id, actor=p.id, action="thread.create", rtype="thread", rid=t.id)
        db.commit()
        return ThreadOut(
            id=t.id,
            subject=escape_for_output(subject),
            patient_id=t.patient_id,
            provider_id=t.provider_id,
            created_at=t.created_at,
        )

    @app.get("/messages/threads", response_model=list[ThreadOut])
    def list_threads(db: DB, p: AnyUser, cipher: Cipher) -> list[ThreadOut]:
        if p.role != "patient" and "messages.read" not in capabilities(
            p.role, orgconfig.effective(db, p.organization_id)
        ):
            raise HTTPException(403, "Insufficient role")
        col = MessageThread.patient_id if p.role == "patient" else MessageThread.provider_id
        rows = db.scalars(
            select(MessageThread)
            .join(
                CareRelationship,
                (
                    (CareRelationship.provider_id == MessageThread.provider_id)
                    & (CareRelationship.patient_id == MessageThread.patient_id)
                    & (CareRelationship.organization_id == MessageThread.organization_id)
                    & CareRelationship.active.is_(True)
                ),
            )
            .where(col == p.id, MessageThread.organization_id == p.organization_id)
            .order_by(MessageThread.id)
        ).all()
        audit.record(db, org=p.organization_id, actor=p.id, action="threads.list", rtype="person", rid=p.id)
        db.commit()
        return [
            ThreadOut(
                id=t.id,
                subject=escape_for_output(cipher.decrypt(t.subject_ciphertext)),
                patient_id=t.patient_id,
                provider_id=t.provider_id,
                created_at=t.created_at,
            )
            for t in rows
        ]

    @app.get("/messages/threads/{thread_id}/messages", response_model=list[MessageOut])
    def list_messages(thread_id: IntId, db: DB, p: AnyUser, cipher: Cipher) -> list[MessageOut]:
        t = authorized_thread(db, p, thread_id)
        rows = db.scalars(select(Message).where(Message.thread_id == t.id).order_by(Message.id)).all()
        audit.record(db, org=p.organization_id, actor=p.id, action="thread.read", rtype="thread", rid=t.id)
        db.commit()
        return [
            MessageOut(
                id=m.id,
                sender_id=m.sender_id,
                created_at=m.created_at,
                body=escape_for_output(cipher.decrypt(m.body_ciphertext)) if m.body_ciphertext else None,
            )
            for m in rows
        ]

    @app.post("/messages/threads/{thread_id}/messages")
    def reply(thread_id: IntId, payload: MessageCreate, db: DB, p: AnyUser, cipher: Cipher) -> dict[str, Any]:
        reject_delegated(p)
        t = authorized_thread(db, p, thread_id)
        if p.role != "patient" and "messages.send" not in capabilities(
            p.role, orgconfig.effective(db, p.organization_id)
        ):
            raise HTTPException(403, "Insufficient role")
        if p.role != "patient":
            safety.ensure_outbound_allowed(
                db, org=p.organization_id, actor=p.id, patient_id=t.patient_id, rtype="thread", rid=t.id
            )
        body = clean_text(payload.body)
        if not body:
            raise HTTPException(422, "Message cannot be blank")
        m = Message(thread_id=t.id, sender_id=p.id, body_ciphertext=cipher.encrypt(body), sensitive=payload.sensitive)
        db.add(m)
        db.flush()
        audit.record(db, org=p.organization_id, actor=p.id, action="message.reply", rtype="thread", rid=t.id)
        db.commit()
        out: dict[str, Any] = {"id": m.id, "thread_id": t.id, "emergency_notice": orgconfig.EMERGENCY_NOTICE}
        if p.role != "patient":
            # Advisory, rule-based, never blocking.
            out["warnings"] = presend.warnings(
                db,
                org=p.organization_id,
                thread_patient_id=t.patient_id,
                body=body,
                labeled_sensitive=payload.sensitive,
            )
        return out

    # ------------------------------------------------------------ admin (org-scoped)
    @app.post("/admin/care-relationships")
    def create_relationship(payload: CareRelationshipCreate, db: DB, p: CareManager) -> dict[str, Any]:
        prov = org_person(db, p.organization_id, payload.provider_id, CLINICAL_ROLES)
        pat = org_person(db, p.organization_id, payload.patient_id, "patient")
        if not prov or not pat:
            audit.record_denied(
                db,
                org=p.organization_id,
                actor=p.id,
                action="care.create",
                rtype="care_relationship",
                rid=f"{payload.provider_id}:{payload.patient_id}",
            )
            raise HTTPException(404, "Provider or patient not found")
        rel = db.scalars(
            select(CareRelationship).where(
                CareRelationship.provider_id == prov.id, CareRelationship.patient_id == pat.id
            )
        ).first()
        if rel and rel.active:
            raise HTTPException(409, "Relationship already active")
        if rel:
            rel.active, rel.ended_at = True, None
        else:
            rel = CareRelationship(organization_id=p.organization_id, provider_id=prov.id, patient_id=pat.id)
            db.add(rel)
        db.flush()
        audit.record(db, org=p.organization_id, actor=p.id, action="care.create", rtype="care_relationship", rid=rel.id)
        db.commit()
        return {"id": rel.id, "active": rel.active}

    @app.post("/admin/care-relationships/{rel_id}/end")
    def end_relationship(rel_id: IntId, db: DB, p: CareManager) -> dict[str, Any]:
        rel = db.get(CareRelationship, rel_id)
        if not rel or rel.organization_id != p.organization_id:
            raise HTTPException(404, "Relationship not found")
        if not rel.active:
            raise HTTPException(409, "Relationship already ended")
        rel.active, rel.ended_at = False, utcnow()
        audit.record(db, org=p.organization_id, actor=p.id, action="care.end", rtype="care_relationship", rid=rel.id)
        db.commit()
        return {"id": rel.id, "active": rel.active}

    @app.post("/admin/instruments/{instrument_id}/versions")
    def add_instrument_version(
        instrument_id: StrId, payload: InstrumentVersionCreate, db: DB, p: InstrumentManager
    ) -> dict[str, Any]:
        for k, q in payload.questions.items():
            if q.min > q.max:
                raise HTTPException(422, f"min > max for {k}")
        if payload.scoring is not None:
            prof = surveys.PROFILES[payload.scoring]
            if not surveys.validate_question_keys(prof, set(payload.questions)) or any(
                q.min != prof.min_value or q.max != prof.max_value for q in payload.questions.values()
            ):
                raise HTTPException(422, f"Questions do not match the {prof.name} item structure")
        inst = db.get(Instrument, instrument_id)
        if inst is None:
            inst = Instrument(id=instrument_id, title=payload.title, current_version=0, scoring=payload.scoring)
            db.add(inst)
        elif inst.scoring != payload.scoring:
            raise HTTPException(409, "An instrument's scoring profile cannot change between versions")
        inst.current_version += 1
        inst.title = payload.title
        db.flush()
        db.add(
            InstrumentVersion(
                instrument_id=inst.id,
                version=inst.current_version,
                questions_json=_canonical({k: v.model_dump() for k, v in payload.questions.items()}),
            )
        )
        audit.record(
            db,
            org=p.organization_id,
            actor=p.id,
            action="instrument.version",
            rtype="instrument",
            rid=f"{inst.id}@{inst.current_version}",
        )
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, "Concurrent version creation; retry") from None
        return {"id": inst.id, "version": inst.current_version}

    @app.get("/admin/audit/verify")
    def verify_audit(db: DB, p: AuditVerifier) -> dict[str, Any]:
        st = audit.verify_chain(db)
        return {"valid": st.valid, "checked": st.checked, "first_bad_id": st.first_bad_id}

    # ------------------------------------------------------------ clinician trend view
    @app.get("/provider/patients/{patient_id}/trends/{instrument_id}")
    def trends(patient_id: StrId, instrument_id: StrId, db: DB, p: ResultReader) -> dict[str, Any]:
        inst = db.get(Instrument, instrument_id)
        if not active_relationship(db, p.organization_id, p.id, patient_id):
            audit.record_denied(
                db, org=p.organization_id, actor=p.id, action="trend.read", rtype="patient", rid=patient_id
            )
            raise HTTPException(404, "Patient not found")
        prof = surveys.PROFILES.get(inst.scoring or "") if inst else None
        if inst is None or prof is None:
            raise HTTPException(404, "No trend profile for this instrument")
        rows = db.execute(
            select(Assignment, Response)
            .join(Response, Response.assignment_id == Assignment.id)
            .where(
                Assignment.patient_id == patient_id,
                Assignment.organization_id == p.organization_id,
                Assignment.instrument_id == inst.id,
            )
            .order_by(Response.submitted_at)
        ).all()
        points: list[dict[str, Any]] = []
        prev: int | None = None
        for a, r in rows:
            change = None if prev is None else r.demo_score - prev
            points.append(
                {
                    "assignment_id": a.id,
                    "instrument_version": a.instrument_version,
                    "submitted_at": r.submitted_at.isoformat(),
                    "score": r.demo_score,
                    "band": surveys.band(prof, r.demo_score),
                    "change_from_previous": change,
                    "meets_mid": change is not None and abs(change) >= prof.mid,
                    "review_status": "reviewed" if r.reviewed_at else "patient-reported, not reviewed",
                }
            )
            prev = r.demo_score
        audit.record(db, org=p.organization_id, actor=p.id, action="trend.read", rtype="patient", rid=patient_id)
        db.commit()
        return {
            "instrument": prof.name,
            "label": surveys.TREND_LABEL,
            "bands": [{"min": lo, "max": hi, "label": lb} for lo, hi, lb in prof.bands],
            "minimal_important_difference": prof.mid,
            "points": points,
        }

    # ------------------------------------------------------------ read views used by the web UI
    @app.get("/me")
    def me(db: DB, p: AnyUser) -> dict[str, Any]:
        """The caller's identity, role and effective capabilities (no patient data)."""
        caps = capabilities(p.role, orgconfig.effective(db, p.organization_id))
        return {"id": p.id, "role": p.role, "organization_id": p.organization_id, "capabilities": sorted(caps)}

    @app.get("/provider/instruments")
    def list_instruments(db: DB, p: SurveyAssigner) -> list[dict[str, Any]]:
        rows = db.scalars(select(Instrument).where(Instrument.active.is_(True)).order_by(Instrument.id)).all()
        return [{"id": i.id, "title": i.title, "version": i.current_version, "scoring": i.scoring} for i in rows]

    @app.get("/provider/assignments")
    def provider_assignments(
        db: DB,
        p: ResultReader,
        patient_id: Annotated[str | None, Query(max_length=80)] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 100,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> list[dict[str, Any]]:
        """Assignments this clinician made, for patients still under their care (worklist)."""
        q = (
            select(Assignment, Response.id)
            .outerjoin(Response, Response.assignment_id == Assignment.id)
            .join(
                CareRelationship,
                (CareRelationship.provider_id == Assignment.provider_id)
                & (CareRelationship.patient_id == Assignment.patient_id)
                & (CareRelationship.organization_id == Assignment.organization_id)
                & CareRelationship.active.is_(True),
            )
            .where(Assignment.provider_id == p.id, Assignment.organization_id == p.organization_id)
        )
        if patient_id is not None:
            q = q.where(Assignment.patient_id == patient_id)
        rows = db.execute(q.order_by(Assignment.id.desc()).limit(limit).offset(offset)).all()
        audit.record(db, org=p.organization_id, actor=p.id, action="assignments.list", rtype="person", rid=p.id)
        db.commit()
        return [
            {
                **_assignment_out(a).model_dump(mode="json"),
                "patient_id": a.patient_id,
                "created_at": a.created_at.isoformat(),
                "has_result": response_id is not None,
            }
            for a, response_id in rows
        ]

    @app.get("/admin/care-relationships")
    def list_relationships(db: DB, p: CareManager, include_ended: bool = False) -> list[dict[str, Any]]:
        q = select(CareRelationship).where(CareRelationship.organization_id == p.organization_id)
        if not include_ended:
            q = q.where(CareRelationship.active.is_(True))
        rows = db.scalars(q.order_by(CareRelationship.id)).all()
        return [
            {
                "id": r.id,
                "provider_id": r.provider_id,
                "patient_id": r.patient_id,
                "active": r.active,
                "created_at": r.created_at.isoformat(),
                "ended_at": r.ended_at.isoformat() if r.ended_at else None,
            }
            for r in rows
        ]

    @app.get("/admin/people")
    def list_people(
        db: DB, p: CareManager, role: Annotated[str | None, Query(pattern="^(provider|nurse|patient)$")] = None
    ) -> list[dict[str, Any]]:
        """Active people in the caller's organization (ids and roles only), for care-team assignment."""
        q = select(Person).where(Person.organization_id == p.organization_id, Person.is_active.is_(True))
        q = q.where(Person.role == role) if role else q.where(Person.role.in_((*CLINICAL_ROLES, "patient")))
        return [{"id": x.id, "role": x.role} for x in db.scalars(q.order_by(Person.id)).all()]

    # ------------------------------------------------------------ staff alerts / patient notices
    @app.get("/staff/alerts")
    def staff_alerts(db: DB, p: AnyUser, include_acknowledged: bool = False) -> list[dict[str, Any]]:
        if p.role == "patient":
            raise HTTPException(403, "Insufficient role")
        q = select(CareAlert).where(CareAlert.recipient_id == p.id, CareAlert.organization_id == p.organization_id)
        if not include_acknowledged:
            q = q.where(CareAlert.acknowledged_at.is_(None))
        rows = db.scalars(q.order_by(CareAlert.id)).all()
        audit.record(db, org=p.organization_id, actor=p.id, action="alerts.list", rtype="person", rid=p.id)
        db.commit()
        return [
            {
                "id": x.id,
                "kind": x.kind,
                "priority": x.priority,
                "patient_id": x.patient_id,
                "ref": x.ref,
                "detail": json.loads(x.detail_json),
                "created_at": x.created_at.isoformat(),
                "acknowledged_at": x.acknowledged_at.isoformat() if x.acknowledged_at else None,
            }
            for x in rows
        ]

    @app.post("/staff/alerts/{alert_id}/acknowledge")
    def ack_alert(alert_id: IntId, db: DB, p: AnyUser) -> dict[str, Any]:
        x = db.get(CareAlert, alert_id)
        if x is None or x.recipient_id != p.id or x.organization_id != p.organization_id:
            raise HTTPException(404, "Alert not found")
        if x.acknowledged_at is None:
            x.acknowledged_by, x.acknowledged_at = p.id, utcnow()
            audit.record(
                db, org=p.organization_id, actor=p.id, action="alert.acknowledge", rtype="care_alert", rid=x.id
            )
            db.commit()
        return {"id": x.id, "acknowledged_at": x.acknowledged_at.isoformat() if x.acknowledged_at else None}

    @app.get("/patient/notices")
    def patient_notices(db: DB, p: Patient) -> list[dict[str, Any]]:
        rows = db.scalars(
            select(PatientNotice).where(PatientNotice.patient_id == p.id).order_by(PatientNotice.id.desc())
        ).all()
        return [
            {"id": n.id, "kind": n.kind, "text": safety.NOTICE_TEXT[n.kind], "created_at": n.created_at.isoformat()}
            for n in rows
        ]

    # ------------------------------------------------------------ care status & staff departure
    @app.post("/admin/patients/{patient_id}/care-status")
    def update_care_status(patient_id: StrId, payload: CareStatusUpdate, db: DB, p: CareManager) -> dict[str, Any]:
        patient = org_person(db, p.organization_id, patient_id, "patient")
        if patient is None:
            raise HTTPException(404, "Patient not found")
        res = safety.set_care_status(db, patient=patient, status=payload.status, actor=p.id)
        db.commit()
        return {"patient_id": patient.id, "care_status": patient.care_status, **res}

    @app.post("/admin/staff/{person_id}/deprovision")
    def deprovision(person_id: StrId, payload: DeprovisionRequest, db: DB, p: CareManager) -> dict[str, Any]:
        departing = org_person(db, p.organization_id, person_id, ("provider", "nurse", "front_desk", "admin"))
        if departing is None:
            raise HTTPException(404, "Staff member not found")
        if departing.id == p.id:
            raise HTTPException(409, "You cannot deprovision yourself")
        successor = None
        if payload.successor_id is not None:
            successor = org_person(db, p.organization_id, payload.successor_id, CLINICAL_ROLES)
            if successor is None or successor.id == departing.id:
                raise HTTPException(422, "Successor must be a different active clinician or nurse in this organization")
        counts = safety.deprovision_staff(
            db, org=p.organization_id, departing=departing, successor=successor, actor=p.id
        )
        db.commit()
        return {"person_id": departing.id, "successor_id": successor.id if successor else None, "reassigned": counts}

    # ------------------------------------------------------------ org configuration & safety minimums
    @app.get("/safety/minimums")
    def safety_minimums(p: AnyUser) -> dict[str, Any]:
        return {"locked_minimums": orgconfig.LOCKED_MINIMUMS, "emergency_notice": orgconfig.EMERGENCY_NOTICE}

    def _config_out(row: OrgConfiguration | None, org: str, settings: orgconfig.OrgSettings) -> dict[str, Any]:
        return {
            "organization_id": org,
            "version": row.version if row else 0,
            "configured": row is not None,
            "accepted_by": row.accepted_by if row else None,
            "accepted_by_name": row.accepted_by_name if row else None,
            "accepted_by_title": row.accepted_by_title if row else None,
            "accepted_at": row.accepted_at.isoformat() if row else None,
            "settings_sha256": row.settings_sha256 if row else orgconfig.settings_sha256(settings),
            "settings": settings.model_dump(mode="json"),
            "locked_minimums": sorted(orgconfig.LOCKED_MINIMUMS),
            "ai_features": staff_ai_routes.status_payload(s, settings),
        }

    @app.get("/admin/org-config")
    def get_org_config(db: DB, p: SettingsManager) -> dict[str, Any]:
        row = orgconfig.current(db, p.organization_id)
        out = _config_out(row, p.organization_id, orgconfig.effective(db, p.organization_id))
        audit.record(
            db, org=p.organization_id, actor=p.id, action="org_config.read", rtype="org_config", rid=out["version"]
        )
        db.commit()
        return out

    @app.get("/admin/org-config/history")
    def org_config_history(db: DB, p: SettingsManager) -> list[dict[str, Any]]:
        rows = db.scalars(
            select(OrgConfiguration)
            .where(OrgConfiguration.organization_id == p.organization_id)
            .order_by(OrgConfiguration.version)
        ).all()
        return [
            {
                "version": r.version,
                "accepted_by": r.accepted_by,
                "accepted_by_name": r.accepted_by_name,
                "accepted_by_title": r.accepted_by_title,
                "accepted_at": r.accepted_at.isoformat(),
                "settings_sha256": r.settings_sha256,
            }
            for r in rows
        ]

    @app.post("/admin/org-config")
    def accept_org_config(payload: OrgConfigAccept, db: DB, p: SettingsManager) -> dict[str, Any]:
        settings = payload.settings
        for pid in (
            settings.safety_contact_id,
            settings.privacy_officer_id,
            settings.patient_experience_contact_id,
            settings.clinical_safety_reviewer_id,
        ):
            if (
                pid is not None
                and org_person(db, p.organization_id, pid, ("provider", "nurse", "front_desk", "admin")) is None
            ):
                raise HTTPException(422, "Named contacts must be active staff in this organization")
        prev = orgconfig.current(db, p.organization_id)
        version = (prev.version if prev else 0) + 1
        if payload.expected_version is not None and payload.expected_version != version - 1:
            raise HTTPException(409, "Configuration changed since it was read; reload and retry")
        row = OrgConfiguration(
            organization_id=p.organization_id,
            version=version,
            settings_json=settings.canonical(),
            settings_sha256=orgconfig.settings_sha256(settings),
            accepted_by=p.id,
            accepted_by_name=clean_text(payload.accepted_by_name),
            accepted_by_title=clean_text(payload.accepted_by_title),
        )
        db.add(row)
        try:
            db.flush()
            audit.record(
                db, org=p.organization_id, actor=p.id, action="org_config.accept", rtype="org_config", rid=version
            )
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, "Concurrent configuration change; retry") from None
        return _config_out(row, p.organization_id, settings)

    # ------------------------------------------------------------ guidopress content (pinned)
    @app.post("/admin/content-pins")
    def pin_content(payload: ContentPinCreate, request: Request, db: DB, p: ContentPinner) -> dict[str, Any]:
        client: GuidopressClient | None = request.app.state.guidopress
        if client is None:
            raise HTTPException(503, "Guidopress integration not configured")
        try:
            c = client.fetch_pinned(payload.slug, payload.revision)
        except GuidopressError as exc:
            raise HTTPException(409, str(exc)) from None
        prop = ContentPinProposal(
            organization_id=p.organization_id,
            slug=payload.slug,
            revision=c.revision,
            title=c.title,
            body=c.body,
            body_sha256=c.sha256,
            proposed_by=p.id,
        )
        db.add(prop)
        db.flush()
        audit.record(
            db,
            org=p.organization_id,
            actor=p.id,
            action="content.pin.propose",
            rtype="content_pin_proposal",
            rid=f"{prop.slug}@{prop.revision}",
        )
        db.commit()
        return {
            "proposal_id": prop.id,
            "slug": prop.slug,
            "revision": prop.revision,
            "sha256": prop.body_sha256,
            "status": "pending_clinician_approval",
        }

    @app.get("/content-pins/proposals")
    def list_proposals(db: DB, p: AnyUser) -> list[dict[str, Any]]:
        caps = capabilities(p.role, orgconfig.effective(db, p.organization_id))
        if not ({"content.approve", "content.pin"} & caps):
            raise HTTPException(403, "Insufficient role")
        rows = db.scalars(
            select(ContentPinProposal)
            .where(ContentPinProposal.organization_id == p.organization_id, ContentPinProposal.status == "pending")
            .order_by(ContentPinProposal.id)
        ).all()
        out = []
        for x in rows:
            live = db.scalars(
                select(ContentPin).where(ContentPin.organization_id == p.organization_id, ContentPin.slug == x.slug)
            ).first()
            out.append(
                {
                    "id": x.id,
                    "slug": x.slug,
                    "revision": x.revision,
                    "title": escape_for_output(x.title),
                    "body": escape_for_output(x.body),
                    "sha256": x.body_sha256,
                    "proposed_by": x.proposed_by,
                    "current_revision": live.revision if live and live.approved_at else None,
                }
            )
        return out

    def _decide(proposal_id: int, db: Session, p: Principal) -> ContentPinProposal:
        x = db.get(ContentPinProposal, proposal_id)
        if x is None or x.organization_id != p.organization_id:
            raise HTTPException(404, "Proposal not found")
        if x.status != "pending":
            raise HTTPException(409, f"Proposal is {x.status}")
        if x.proposed_by == p.id:
            raise HTTPException(403, "Separation of duties: the proposer cannot approve")
        return x

    @app.post("/content-pins/proposals/{proposal_id}/approve")
    def approve_proposal(proposal_id: IntId, db: DB, p: ContentApprover) -> dict[str, Any]:
        x = _decide(proposal_id, db, p)
        now = utcnow()
        pin = db.scalars(
            select(ContentPin).where(ContentPin.organization_id == p.organization_id, ContentPin.slug == x.slug)
        ).first()
        if pin is None:
            pin = ContentPin(organization_id=p.organization_id, slug=x.slug)
            db.add(pin)
        pin.revision, pin.title, pin.body, pin.body_sha256 = x.revision, x.title, x.body, x.body_sha256
        pin.pinned_by, pin.pinned_at = x.proposed_by, x.proposed_at
        pin.approved_by, pin.approved_at, pin.recalled_at = p.id, now, None
        x.status, x.decided_by, x.decided_at = "approved", p.id, now
        db.flush()
        audit.record(
            db,
            org=p.organization_id,
            actor=p.id,
            action=f"content.pin.approve.{p.role}",
            rtype="content_pin",
            rid=f"{pin.slug}@{pin.revision}",
        )
        db.commit()
        return {"slug": pin.slug, "revision": pin.revision, "sha256": pin.body_sha256, "approved_by": p.id}

    @app.post("/content-pins/proposals/{proposal_id}/reject")
    def reject_proposal(proposal_id: IntId, db: DB, p: ContentApprover) -> dict[str, Any]:
        x = _decide(proposal_id, db, p)
        x.status, x.decided_by, x.decided_at = "rejected", p.id, utcnow()
        audit.record(
            db,
            org=p.organization_id,
            actor=p.id,
            action=f"content.pin.reject.{p.role}",
            rtype="content_pin_proposal",
            rid=f"{x.slug}@{x.revision}",
        )
        db.commit()
        return {"id": x.id, "status": x.status}

    @app.post("/admin/content-recalls/sync")
    def sync_recalls(request: Request, db: DB, p: ContentPinner) -> dict[str, Any]:
        client: GuidopressClient | None = request.app.state.guidopress
        if client is None:
            raise HTTPException(503, "Guidopress integration not configured")
        try:
            res = content.sync_recalls(db, client)
        except GuidopressError as exc:
            raise HTTPException(502, str(exc)) from None
        audit.record(
            db, org=p.organization_id, actor=p.id, action="content.recalls.sync", rtype="content_pin", rid="recalls"
        )
        db.commit()
        return res

    @app.get("/content/{slug}")
    def read_content(
        slug: Annotated[str, Path(max_length=120, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")], db: DB, p: AnyUser
    ) -> dict[str, Any]:
        pin = db.scalars(
            select(ContentPin).where(
                ContentPin.organization_id == p.organization_id,
                ContentPin.slug == slug,
                ContentPin.approved_at.is_not(None),
                ContentPin.recalled_at.is_(None),
            )
        ).first()
        if pin is None:
            raise HTTPException(404, "Content not found")
        return {
            "slug": pin.slug,
            "revision": pin.revision,
            "title": escape_for_output(pin.title),
            "body": escape_for_output(pin.body),
            "sha256": pin.body_sha256,
            "source": "guidopress",
        }

    app.include_router(features_router)
    app.include_router(staff_ai_routes.router)
    app.include_router(pathway_router)
    return app


def app_factory() -> FastAPI:  # uvicorn --factory staffmissive.main:app_factory
    return create_app()
