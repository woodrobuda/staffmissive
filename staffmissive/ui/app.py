# Copyright 2026 Roy Woods
"""staffmissive web UI for the care team (provider, nurse, admin, front desk) and for patients.

Pages call the existing JSON API in-process as the signed-in person, so the policy capabilities, care-relationship
checks (object-level authorization), safety rules, field encryption and the audit trail apply unchanged. The API
HTML-escapes message text for legacy consumers; the UI unescapes once and lets Jinja2 escape on output. The UI
does not import the AI layer and works the same whether ``REPO_AI_*`` is enabled or not.
"""

from __future__ import annotations

import secrets
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from starlette.applications import Starlette
from starlette.responses import Response
from starlette.types import ASGIApp

from staffmissive.ui.kit import (
    LOOPBACK_HOSTS,
    ApiClient,
    ApiError,
    Ctx,
    LoginMode,
    NavItem,
    UIConfig,
    UIError,
    UIKit,
    UIUser,
    redirect,
    require_confirmation,
)

HERE = Path(__file__).resolve().parent
STAFF = ("provider", "nurse", "admin", "front_desk")


def _can(cap: str) -> Any:
    return lambda u: cap in u.get("capabilities", ())


def _patient(u: UIUser) -> bool:
    return u.has("patient")


NAV = (
    NavItem("/", "Overview", lambda u: True),
    NavItem("/worklist", "Worklist", lambda u: u.has(*STAFF)),
    NavItem("/patients", "My patients", _can("patients.list")),
    NavItem("/my/surveys", "My surveys", _patient),
    NavItem("/messages", "Messages", lambda u: _patient(u) or "messages.read" in u.get("capabilities", ())),
    NavItem("/my/notices", "Notices", _patient),
    NavItem("/admin/relationships", "Care teams", _can("care.manage")),
)


async def whoami(api: ApiClient) -> UIUser:
    me = await api.call("GET", "/me")
    return UIUser(
        user_id=str(me["id"]),
        roles=frozenset({str(me["role"])}),
        extra=(("capabilities", tuple(me["capabilities"])), ("organization_id", me["organization_id"])),
    )


def _dev_headers(form: Mapping[str, str]) -> dict[str, str]:
    return {"x-demo-user": form.get("user", "").strip()[:80]}


def _require(ctx: Ctx, allowed: bool) -> None:
    if not allowed:
        raise UIError(403, "Your role does not allow this page or action.")


def _caps(ctx: Ctx) -> tuple[str, ...]:
    caps: tuple[str, ...] = ctx.user.get("capabilities", ())
    return caps


# --------------------------------------------------------------------------------------------------- shared
async def overview(ctx: Ctx) -> Response:
    stats: list[tuple[str, int, str]] = []
    if ctx.user.has("patient"):
        surveys = await ctx.api.call("GET", "/patient/assignments")
        stats.append(("open surveys", sum(a["status"] == "assigned" for a in surveys), "/my/surveys"))
        stats.append(("conversations", len(await ctx.api.call("GET", "/messages/threads")), "/messages"))
        stats.append(("notices", len(await ctx.api.call("GET", "/patient/notices")), "/my/notices"))
    else:
        stats.append(("open alerts", len(await ctx.api.call("GET", "/staff/alerts")), "/worklist"))
        if "patients.list" in _caps(ctx):
            stats.append(("patients in my care", len(await ctx.api.call("GET", "/provider/patients")), "/patients"))
        if "messages.read" in _caps(ctx):
            stats.append(("conversations", len(await ctx.api.call("GET", "/messages/threads")), "/messages"))
        if "care.manage" in _caps(ctx):
            rels = await ctx.api.call("GET", "/admin/care-relationships")
            stats.append(("active care relationships", len(rels), "/admin/relationships"))
    return ctx.render("overview.html", "Overview", stats=stats)


async def worklist(ctx: Ctx) -> Response:
    _require(ctx, not ctx.user.has("patient"))
    include = ctx.request.query_params.get("all") == "1"
    alerts = await ctx.api.call("GET", "/staff/alerts", params={"include_acknowledged": str(include).lower()})
    assignments: list[dict[str, Any]] = []
    if "results.read" in _caps(ctx):
        assignments = await ctx.api.call("GET", "/provider/assignments")
    return ctx.render("worklist.html", "Worklist", alerts=alerts, assignments=assignments, include=include)


async def ack_alert(ctx: Ctx) -> Response:
    alert_id = ctx.path_int("alert_id")
    require_confirmation(ctx.form, reason_required=False)
    await ctx.api.call("POST", f"/staff/alerts/{alert_id}/acknowledge")
    ctx.flash("Alert acknowledged.", "ok")
    return redirect("/worklist")


# -------------------------------------------------------------------------------------------------- patients
async def patients(ctx: Ctx) -> Response:
    _require(ctx, "patients.list" in _caps(ctx))
    rows = await ctx.api.call("GET", "/provider/patients")
    return ctx.render("patients.html", "My patients", patients=rows)


async def _my_patient(ctx: Ctx, patient_id: str) -> None:
    ids = {p["id"] for p in await ctx.api.call("GET", "/provider/patients")}
    if patient_id not in ids:
        raise UIError(404, "That record does not exist or is not visible to you.")


async def patient_detail(ctx: Ctx) -> Response:
    _require(ctx, "patients.list" in _caps(ctx))
    patient_id = ctx.request.path_params["patient_id"]
    await _my_patient(ctx, patient_id)
    instruments: list[dict[str, Any]] = []
    assignments: list[dict[str, Any]] = []
    trends: list[dict[str, Any]] = []
    if "surveys.assign" in _caps(ctx):
        instruments = await ctx.api.call("GET", "/provider/instruments")
    if "results.read" in _caps(ctx):
        assignments = await ctx.api.call("GET", "/provider/assignments", params={"patient_id": patient_id})
        scored = instruments or [{"id": "phq-9", "scoring": "phq9"}, {"id": "gad-7", "scoring": "gad7"}]
        for inst in scored:
            if not inst.get("scoring"):
                continue
            try:
                trend = await ctx.api.call("GET", f"/provider/patients/{patient_id}/trends/{inst['id']}")
            except ApiError as exc:
                if exc.status != 404:
                    raise
                continue
            if trend["points"]:
                trends.append(trend)
    return ctx.render(
        "patient_detail.html",
        f"Patient {patient_id}",
        patient_id=patient_id,
        instruments=instruments,
        assignments=assignments,
        trends=trends,
        idem=f"ui-{secrets.token_urlsafe(12)}",
        can_assign="surveys.assign" in _caps(ctx),
        can_thread="threads.create" in _caps(ctx),
    )


async def assign_survey(ctx: Ctx) -> Response:
    patient_id = ctx.request.path_params["patient_id"]
    body: dict[str, Any] = {"patient_id": patient_id, "idempotency_key": ctx.form.get("idempotency_key", "")}
    due = ctx.form.get("due_date", "").strip()
    if due:
        body["due_at"] = f"{due}T23:59:00+00:00"
    instrument = ctx.form.get("instrument_id", "")
    if not instrument or len(instrument) > 80 or not instrument.replace("-", "").replace("_", "").isalnum():
        raise UIError(400, "Choose a survey.")
    result = await ctx.api.call("POST", f"/surveys/{instrument}/assignments", json=body)
    ctx.flash(
        "Survey already assigned (repeat submission ignored)." if result["idempotent_replay"] else "Survey assigned.",
        "ok",
    )
    return redirect(f"/patients/{patient_id}")


async def cancel_assignment(ctx: Ctx) -> Response:
    assignment_id = ctx.path_int("assignment_id")
    require_confirmation(ctx.form, reason_required=False)
    await ctx.api.call("POST", f"/provider/assignments/{assignment_id}/cancel")
    ctx.flash("Assignment cancelled.", "ok")
    return redirect("/worklist")


async def assignment_result(ctx: Ctx) -> Response:
    assignment_id = ctx.path_int("assignment_id")
    result = await ctx.api.call("GET", f"/provider/assignments/{assignment_id}/result")
    return ctx.render("result.html", f"Survey result #{assignment_id}", result=result)


# -------------------------------------------------------------------------------------------------- messages
async def threads(ctx: Ctx) -> Response:
    rows = await ctx.api.call("GET", "/messages/threads")
    return ctx.render("threads.html", "Messages", threads=rows)


async def new_thread(ctx: Ctx) -> Response:
    data = {k: ctx.form.get(k, "") for k in ("patient_id", "subject", "body")}
    thread = await ctx.api.call("POST", "/messages/threads", json=data)
    ctx.flash("Conversation started.", "ok")
    return redirect(f"/messages/{thread['id']}")


async def thread_view(ctx: Ctx) -> Response:
    thread_id = ctx.path_int("thread_id")
    messages = await ctx.api.call("GET", f"/messages/threads/{thread_id}/messages")
    meta = next((t for t in await ctx.api.call("GET", "/messages/threads") if t["id"] == thread_id), None)
    return ctx.render(
        "thread.html",
        "Conversation",
        thread=meta,
        thread_id=thread_id,
        messages=messages,
        can_send=ctx.user.has("patient") or "messages.send" in _caps(ctx),
    )


async def reply(ctx: Ctx) -> Response:
    thread_id = ctx.path_int("thread_id")
    body = {"body": ctx.form.get("body", ""), "sensitive": ctx.form.get("sensitive") == "yes"}
    out = await ctx.api.call("POST", f"/messages/threads/{thread_id}/messages", json=body)
    ctx.flash("Message sent. " + out["emergency_notice"], "ok")
    for warning in out.get("warnings", []):
        ctx.flash("Advisory: " + str(warning.get("message", "")), "info")
    return redirect(f"/messages/{thread_id}")


# --------------------------------------------------------------------------------------------------- patient
async def my_surveys(ctx: Ctx) -> Response:
    _require(ctx, ctx.user.has("patient"))
    rows = await ctx.api.call("GET", "/patient/assignments")
    return ctx.render("my_surveys.html", "My surveys", assignments=rows)


async def my_survey(ctx: Ctx) -> Response:
    _require(ctx, ctx.user.has("patient"))
    assignment_id = ctx.path_int("assignment_id")
    assignment = await ctx.api.call("GET", f"/patient/assignments/{assignment_id}")
    if ctx.request.method == "GET":
        questions = sorted(assignment["questions"].items(), key=lambda kv: (len(kv[0]), kv[0]))
        return ctx.render("survey.html", "Survey", assignment=assignment, questions=questions, outcome=None)
    answers: dict[str, int] = {}
    for key in assignment["questions"]:
        raw = ctx.form.get(f"q_{key}", "")
        if raw.lstrip("-").isdigit():
            answers[key] = int(raw)
        elif ctx.form.get("action") == "submit":
            raise UIError(400, "Answer every question before submitting.")
    if ctx.form.get("action") == "save":
        out = await ctx.api.call("POST", f"/assignments/{assignment_id}/progress", json={"answers": answers})
        outcome = {
            "notice": f"Progress saved: {out['answered']} of {out['total']} answered.",
            "crisis": out.get("crisis"),
        }
    else:
        require_confirmation(ctx.form, reason_required=False)
        outcome = await ctx.api.call("POST", f"/assignments/{assignment_id}/responses", json={"answers": answers})
    return ctx.render("survey.html", "Survey", assignment=assignment, questions=[], outcome=outcome)


async def my_notices(ctx: Ctx) -> Response:
    _require(ctx, ctx.user.has("patient"))
    rows = await ctx.api.call("GET", "/patient/notices")
    return ctx.render("notices.html", "Notices", notices=rows)


# ----------------------------------------------------------------------------------------------------- admin
async def relationships(ctx: Ctx) -> Response:
    _require(ctx, "care.manage" in _caps(ctx))
    include = ctx.request.query_params.get("all") == "1"
    rels = await ctx.api.call("GET", "/admin/care-relationships", params={"include_ended": str(include).lower()})
    people = await ctx.api.call("GET", "/admin/people")
    return ctx.render(
        "relationships.html",
        "Care teams",
        relationships=rels,
        clinicians=[p for p in people if p["role"] != "patient"],
        patients=[p for p in people if p["role"] == "patient"],
        include=include,
    )


async def create_relationship(ctx: Ctx) -> Response:
    body = {"provider_id": ctx.form.get("provider_id", ""), "patient_id": ctx.form.get("patient_id", "")}
    await ctx.api.call("POST", "/admin/care-relationships", json=body)
    ctx.flash("Care relationship created.", "ok")
    return redirect("/admin/relationships")


async def end_relationship(ctx: Ctx) -> Response:
    rel_id = ctx.path_int("rel_id")
    require_confirmation(ctx.form, reason_required=False)
    await ctx.api.call("POST", f"/admin/care-relationships/{rel_id}/end")
    ctx.flash("Care relationship ended. The clinician no longer sees this patient.", "ok")
    return redirect("/admin/relationships")


def create_ui_app(
    api_app: ASGIApp | None = None, allowed_hosts: frozenset[str] = LOOPBACK_HOSTS, secure_cookies: bool = False
) -> Starlette:
    if api_app is None:
        from staffmissive.main import create_app

        api_app = create_app()
    settings = getattr(getattr(api_app, "state", None), "settings", None)
    dev = bool(settings and settings.staffmissive_allow_demo_identity and not settings.is_production)
    kit = UIKit(
        UIConfig(
            title="Staffmissive",
            api_app=api_app,
            template_dir=HERE / "templates",
            static_css=HERE / "static" / "ui.css",
            whoami=whoami,
            login=LoginMode(dev_enabled=dev, dev_fields=(("user", "Demo person id"),), dev_headers=_dev_headers),
            nav=NAV,
            banner="Synthetic data only. Not for emergencies: call 911, or call or text 988 in a mental health crisis.",
            allowed_hosts=allowed_hosts,
            secure_cookies=secure_cookies,
        )
    )
    kit.page("/", overview)
    kit.page("/worklist", worklist)
    kit.page("/alerts/{alert_id}/acknowledge", ack_alert, ("POST",))
    kit.page("/patients", patients)
    kit.page("/patients/{patient_id}", patient_detail)
    kit.page("/patients/{patient_id}/assign", assign_survey, ("POST",))
    kit.page("/assignments/{assignment_id}/cancel", cancel_assignment, ("POST",))
    kit.page("/assignments/{assignment_id}/result", assignment_result)
    kit.page("/messages", threads)
    kit.page("/messages/new", new_thread, ("POST",))
    kit.page("/messages/{thread_id}", thread_view)
    kit.page("/messages/{thread_id}/reply", reply, ("POST",))
    kit.page("/my/surveys", my_surveys)
    kit.page("/my/surveys/{assignment_id}", my_survey, ("GET", "POST"))
    kit.page("/my/notices", my_notices)
    kit.page("/admin/relationships", relationships)
    kit.page("/admin/relationships/new", create_relationship, ("POST",))
    kit.page("/admin/relationships/{rel_id}/end", end_relationship, ("POST",))
    return kit.build()
