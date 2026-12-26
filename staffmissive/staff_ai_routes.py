# Copyright 2026 Roy Woods
"""Staff-side AI endpoints (reply suggestions, thread summaries) and the patient's AI preference.

Nothing here sends, books, schedules or changes clinical state. See staffmissive.staff_assist and docs/AI.md.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit, orgconfig, staff_assist
from .auth import Principal, get_principal, require_role
from .config import Settings
from .crypto import FieldCipher
from .models import Message, Person
from .policy import capabilities, require_capability
from .sanitize import clean_text, escape_for_output

router = APIRouter()
IntId = Annotated[int, Path(ge=1, le=2**31 - 1)]


def _db(request: Request) -> Iterator[Session]:
    yield from request.app.state.db.session()


def _cipher(request: Request) -> FieldCipher:
    c: FieldCipher = request.app.state.cipher
    return c


DB = Annotated[Session, Depends(_db)]
Cipher = Annotated[FieldCipher, Depends(_cipher)]
AnyUser = Annotated[Principal, Depends(get_principal)]
Patient = Annotated[Principal, Depends(require_role("patient"))]
AIUser = Annotated[Principal, Depends(require_capability("ai.assist"))]

MAX_MESSAGES = 50


class SuggestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    instruction: str = Field(default="", max_length=500)


class PreferenceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    allowed: bool


def status_payload(s: Settings, org: orgconfig.OrgSettings) -> dict[str, Any]:
    on = s.staffmissive_ai_enabled and org.features.ai_staff_assist
    return {
        "ai_features": "enabled" if on else "disabled",
        "deployment_enabled": s.staffmissive_ai_enabled,
        "org_enabled": org.features.ai_staff_assist,
        "provider": s.staffmissive_ai_provider if s.staffmissive_ai_enabled else None,
        "model": s.staffmissive_ai_model if s.staffmissive_ai_enabled else None,
        "endpoint_is_local": s.ai_endpoint_is_local,
        "staff_side_only": True,
        "include_sensitive_messages": org.ai_include_sensitive_messages,
        "patient_default": "opted_out" if org.patient_ai_opt_out_default else "opted_in",
        "label": staff_assist.AI_LABEL,
        "never": list(staff_assist.NEVER),
    }


def status_for(request: Request, db: Session, org: str) -> dict[str, Any]:
    return status_payload(request.app.state.settings, orgconfig.effective(db, org))


def _gate(request: Request, db: Session, p: Principal, thread_id: int, action: str) -> tuple[Any, Any]:
    """All checks before any message content is read. Returns (thread, org settings)."""
    if p.delegated:  # automated actors cannot drive AI on patient threads
        raise HTTPException(403, "Automated actors cannot use AI assistance")
    s: Settings = request.app.state.settings
    org = orgconfig.effective(db, p.organization_id)
    if not (s.staffmissive_ai_enabled and org.features.ai_staff_assist):
        raise HTTPException(404, "Feature not enabled")
    if "messages.read" not in capabilities(p.role, org):
        raise HTTPException(403, "Insufficient role")
    from .main import authorized_thread  # same participant + relationship check as reading the thread

    t = authorized_thread(db, p, thread_id)
    patient = db.get(Person, t.patient_id)
    allowed = patient.ai_assist_allowed if patient is not None else None
    if allowed is None:
        allowed = not org.patient_ai_opt_out_default
    if not allowed:
        audit.record(
            db, org=p.organization_id, actor=p.id, action=action, rtype="thread", rid=t.id, outcome="patient_opted_out"
        )
        db.commit()
        raise HTTPException(403, "This patient has not allowed AI assistance on their messages")
    return t, org


def _transcript(
    db: Session, cipher: FieldCipher, t: Any, org: orgconfig.OrgSettings
) -> tuple[list[tuple[str, str]], int]:
    rows = db.scalars(select(Message).where(Message.thread_id == t.id).order_by(Message.id)).all()
    out: list[tuple[str, str]] = []
    excluded = 0
    for m in rows[-MAX_MESSAGES:]:
        if m.body_ciphertext is None:  # redacted
            continue
        if m.sensitive and not org.ai_include_sensitive_messages:
            excluded += 1
            continue
        who = "patient" if m.sender_id == t.patient_id else "staff"
        out.append((who, cipher.decrypt(m.body_ciphertext)))
    return out, excluded


def _complete(request: Request, prompt: str) -> tuple[str, str]:
    provider: staff_assist.Provider = request.app.state.ai_provider or staff_assist.make_provider(
        request.app.state.settings
    )
    try:
        return clean_text(provider.complete(staff_assist.SYSTEM_PROMPT, prompt)), provider.name
    except staff_assist.AIProviderError as exc:
        raise HTTPException(502, "AI model endpoint unavailable") from exc


@router.get("/staff/ai/status")
def ai_status(request: Request, db: DB, p: AnyUser) -> dict[str, Any]:
    if p.role == "patient":
        raise HTTPException(403, "Insufficient role")
    return status_for(request, db, p.organization_id)


@router.post("/staff/ai/threads/{thread_id}/reply-suggestion")
def reply_suggestion(
    thread_id: IntId, payload: SuggestIn, request: Request, db: DB, p: AIUser, cipher: Cipher
) -> dict[str, Any]:
    action = "ai.reply_suggestion"
    t, org = _gate(request, db, p, thread_id, action)
    transcript, excluded = _transcript(db, cipher, t, org)
    if not transcript:
        raise HTTPException(409, "No messages available to AI in this thread")
    text, provider = _complete(request, staff_assist.build_prompt("reply", transcript, clean_text(payload.instruction)))
    withheld = None
    if not text:
        withheld = "empty"
    elif staff_assist.contains_dosing(text):
        withheld = "possible_dosing_instructions"
    audit.record(
        db,
        org=p.organization_id,
        actor=p.id,
        action=action,
        rtype="thread",
        rid=t.id,
        outcome=f"withheld_{withheld}" if withheld else "success",
    )
    db.commit()
    return {
        "thread_id": t.id,
        "suggestion": None if withheld else escape_for_output(text),
        "withheld_reason": withheld,
        "label": staff_assist.AI_LABEL,
        "ai_generated": True,
        "status": "draft",
        "sent": False,
        "provider": provider,
        "model": request.app.state.settings.staffmissive_ai_model,
        "messages_used": len(transcript),
        "sensitive_messages_excluded": excluded,
        "next_step": "Review and edit, then send it yourself with the normal reply. Pre-send warnings still apply.",
    }


@router.post("/staff/ai/threads/{thread_id}/summary")
def thread_summary(thread_id: IntId, request: Request, db: DB, p: AIUser, cipher: Cipher) -> dict[str, Any]:
    action = "ai.thread_summary"
    t, org = _gate(request, db, p, thread_id, action)
    transcript, excluded = _transcript(db, cipher, t, org)
    if not transcript:
        raise HTTPException(409, "No messages available to AI in this thread")
    text, provider = _complete(request, staff_assist.build_prompt("summary", transcript))
    audit.record(db, org=p.organization_id, actor=p.id, action=action, rtype="thread", rid=t.id)
    db.commit()
    return {
        "thread_id": t.id,
        "summary": escape_for_output(text),
        "label": staff_assist.SUMMARY_LABEL,
        "ai_generated": True,
        "patient_visible": False,
        "provider": provider,
        "model": request.app.state.settings.staffmissive_ai_model,
        "messages_used": len(transcript),
        "sensitive_messages_excluded": excluded,
    }


@router.post("/patient/ai-preference")
def ai_preference(payload: PreferenceIn, db: DB, p: Patient) -> dict[str, Any]:
    """Patient choice: may staff use AI assistance on my messages? (Staff-side only; patients never see AI.)"""
    me = db.get(Person, p.id)
    if me is None:  # pragma: no cover - principal was loaded from this row
        raise HTTPException(404, "Not found")
    me.ai_assist_allowed = payload.allowed
    audit.record(
        db,
        org=p.organization_id,
        actor=p.id,
        action=f"ai.patient_preference.{str(payload.allowed).lower()}",
        rtype="person",
        rid=p.id,
    )
    db.commit()
    return {"ai_assist_allowed": payload.allowed}
