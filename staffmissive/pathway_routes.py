"""HTTP routes for the synthetic diabetes condition pathway. Python reference only."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit, pathway
from .auth import Principal, get_principal, reject_delegated, require_role
from .channel import SYNTHETIC_LABEL, PatientChannelAdapter
from .crypto import FieldCipher
from .lab_simulator import emit
from .models import ConditionFlag, Observation, PathwayRelease
from .policy import require_capability
from .sanitize import clean_text

router = APIRouter()
IntId = Annotated[int, Path(ge=1, le=2**31 - 1)]
StrId = Annotated[str, Path(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9._:-]+$")]


def _db(request: Request) -> Iterator[Session]:
    yield from request.app.state.db.session()


def _cipher(request: Request) -> FieldCipher:
    c: FieldCipher = request.app.state.cipher
    return c


def _adapter(request: Request) -> PatientChannelAdapter:
    a: PatientChannelAdapter = request.app.state.channel_adapter
    return a


DB = Annotated[Session, Depends(_db)]
Cipher = Annotated[FieldCipher, Depends(_cipher)]
Adapter = Annotated[PatientChannelAdapter, Depends(_adapter)]
Patient = Annotated[Principal, Depends(require_role("patient"))]
ResultReader = Annotated[Principal, Depends(require_capability("results.read"))]
AnyUser = Annotated[Principal, Depends(get_principal)]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _require_feature(db: Session, org: str) -> None:
    if not pathway.feature_on(db, org):
        raise HTTPException(404, "Feature not enabled")


def _staff_flag(db: Session, p: Principal, flag_id: int, action: str) -> ConditionFlag:
    _require_feature(db, p.organization_id)
    flag = db.get(ConditionFlag, flag_id)
    if (
        flag is None
        or flag.organization_id != p.organization_id
        or pathway.patient_in_care(db, p.organization_id, p.id, flag.patient_id) is None
    ):
        audit.record_denied(db, org=p.organization_id, actor=p.id, action=action, rtype="condition_flag", rid=flag_id)
        raise HTTPException(404, "Flag not found")
    return flag


class ReviewIn(_In):
    reason: str = Field(min_length=8, max_length=500)


class ReleaseIn(_In):
    message: str = Field(min_length=8, max_length=2000)
    education_slugs: list[str] | None = None


class SimulateIn(_In):
    source_patient_id: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9._:-]+$")
    scenario: Literal["elevated", "normal"] = "elevated"
    correlation_id: str = Field(default="pw-sim-0001", min_length=8, max_length=80, pattern=r"^[A-Za-z0-9._:-]+$")


@router.get("/provider/patients/{patient_id}/observations")
def list_observations(patient_id: StrId, db: DB, p: ResultReader, cipher: Cipher) -> dict[str, Any]:
    _require_feature(db, p.organization_id)
    if pathway.patient_in_care(db, p.organization_id, p.id, patient_id) is None:
        audit.record_denied(
            db, org=p.organization_id, actor=p.id, action="observation.read", rtype="patient", rid=patient_id
        )
        raise HTTPException(404, "Patient not found")
    rows = db.scalars(
        select(Observation)
        .where(Observation.patient_id == patient_id, Observation.organization_id == p.organization_id)
        .order_by(Observation.effective_at)
    ).all()
    audit.record(db, org=p.organization_id, actor=p.id, action="observation.read", rtype="patient", rid=patient_id)
    db.commit()
    return {
        "label": SYNTHETIC_LABEL,
        "items": [
            {
                "id": r.id,
                "code": r.code,
                "display": r.display,
                "value": float(cipher.decrypt(r.value_ciphertext)),
                "unit": r.unit,
                "effective_at": r.effective_at.isoformat(),
                "source_record_id": r.source_record_id,
                "released": r.released_at is not None,
            }
            for r in rows
        ],
    }


@router.get("/provider/condition-flags")
def list_flags(db: DB, p: ResultReader, cipher: Cipher) -> dict[str, Any]:
    _require_feature(db, p.organization_id)
    rows = db.scalars(
        select(ConditionFlag).where(ConditionFlag.organization_id == p.organization_id).order_by(ConditionFlag.id)
    ).all()
    visible = [f for f in rows if pathway.patient_in_care(db, p.organization_id, p.id, f.patient_id) is not None]
    audit.record(db, org=p.organization_id, actor=p.id, action="condition.list", rtype="person", rid=p.id)
    db.commit()
    return {"label": SYNTHETIC_LABEL, "items": [pathway.flag_out(db, cipher, f) for f in visible]}


@router.get("/provider/condition-flags/{flag_id}")
def get_flag(flag_id: IntId, db: DB, p: ResultReader, cipher: Cipher) -> dict[str, Any]:
    flag = _staff_flag(db, p, flag_id, "condition.read")
    if flag.status == "proposed":
        flag.status = "under_review"
        audit.record(
            db, org=p.organization_id, actor=p.id, action="condition.review.open", rtype="condition_flag", rid=flag.id
        )
    audit.record(db, org=p.organization_id, actor=p.id, action="condition.read", rtype="condition_flag", rid=flag.id)
    db.commit()
    return pathway.flag_out(db, cipher, flag)


@router.post("/provider/condition-flags/{flag_id}/confirm")
def confirm_flag(flag_id: IntId, payload: ReviewIn, db: DB, p: ResultReader, cipher: Cipher) -> dict[str, Any]:
    reject_delegated(p)
    flag = _staff_flag(db, p, flag_id, "condition.confirm")
    reason = clean_text(payload.reason)
    if len(reason) < 8:
        raise HTTPException(422, "A specific reason is required")
    try:
        pathway.review_flag(db, cipher, flag=flag, actor_id=p.id, actor_role=p.role, action="confirm", reason=reason)
    except PermissionError:
        raise HTTPException(403, "Insufficient role") from None
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    db.commit()
    return pathway.flag_out(db, cipher, flag)


@router.post("/provider/condition-flags/{flag_id}/dismiss")
def dismiss_flag(flag_id: IntId, payload: ReviewIn, db: DB, p: ResultReader, cipher: Cipher) -> dict[str, Any]:
    reject_delegated(p)
    flag = _staff_flag(db, p, flag_id, "condition.dismiss")
    reason = clean_text(payload.reason)
    if len(reason) < 8:
        raise HTTPException(422, "A specific reason is required")
    try:
        pathway.review_flag(db, cipher, flag=flag, actor_id=p.id, actor_role=p.role, action="dismiss", reason=reason)
    except PermissionError:
        raise HTTPException(403, "Insufficient role") from None
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    db.commit()
    return pathway.flag_out(db, cipher, flag)


@router.post("/provider/condition-flags/{flag_id}/release")
def release_flag(
    flag_id: IntId, payload: ReleaseIn, db: DB, p: ResultReader, cipher: Cipher, adapter: Adapter
) -> dict[str, Any]:
    reject_delegated(p)
    flag = _staff_flag(db, p, flag_id, "condition.release")
    message = clean_text(payload.message)
    if len(message) < 8:
        raise HTTPException(422, "A clinician-written message is required")
    try:
        rel = pathway.release_flag(
            db,
            cipher,
            adapter,
            flag=flag,
            actor_id=p.id,
            message=message,
            education_slugs=payload.education_slugs,
        )
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    except LookupError:
        raise HTTPException(404, "Content not found") from None
    db.commit()
    return pathway.release_out(db, cipher, rel, include_values=True)


@router.get("/patient/pathway/releases")
def my_releases(db: DB, p: Patient, cipher: Cipher) -> dict[str, Any]:
    _require_feature(db, p.organization_id)
    rows = db.scalars(select(PathwayRelease).where(PathwayRelease.patient_id == p.id).order_by(PathwayRelease.id)).all()
    audit.record(db, org=p.organization_id, actor=p.id, action="release.list", rtype="person", rid=p.id)
    db.commit()
    return {
        "label": SYNTHETIC_LABEL,
        "items": [pathway.release_out(db, cipher, r, include_values=True) for r in rows],
    }


@router.post("/patient/pathway/releases/{release_id}/viewed")
def view_release(release_id: IntId, db: DB, p: Patient, cipher: Cipher) -> dict[str, Any]:
    _require_feature(db, p.organization_id)
    rel = db.get(PathwayRelease, release_id)
    if rel is None or rel.patient_id != p.id or rel.organization_id != p.organization_id:
        audit.record_denied(
            db, org=p.organization_id, actor=p.id, action="results.viewed", rtype="pathway_release", rid=release_id
        )
        raise HTTPException(404, "Release not found")
    pathway.mark_results_viewed(db, rel, p.id)
    db.commit()
    return pathway.release_out(db, cipher, rel, include_values=True)


@router.post("/dev/pathway/simulate")
def simulate(payload: SimulateIn, request: Request, db: DB, p: AnyUser, cipher: Cipher) -> dict[str, Any]:
    settings = request.app.state.settings
    if settings.is_production:
        raise HTTPException(404, "Not found")
    _require_feature(db, p.organization_id)
    if p.role not in ("provider", "nurse", "admin"):
        raise HTTPException(403, "Insufficient role")
    try:
        result = emit(
            db,
            cipher,
            org=p.organization_id,
            source_patient_id=payload.source_patient_id,
            scenario=payload.scenario,
            correlation_id=payload.correlation_id,
        )
    except LookupError:
        raise HTTPException(404, "Patient not found") from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    audit.record(
        db, org=p.organization_id, actor=p.id, action="lab.simulate", rtype="patient", rid=result["patient_id"]
    )
    db.commit()
    return result
