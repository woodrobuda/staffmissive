"""Staff-side AI assistance: off by default, staff only, visibility-respecting, audited, never sends."""

from __future__ import annotations

import ast
import os
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select

from staffmissive import staff_assist as ai
from staffmissive.config import ConfigError
from staffmissive.main import create_app
from staffmissive.models import AuditEvent, Message

from .conftest import build, demo, make_settings

ROOT = Path(__file__).resolve().parents[1] / "staffmissive"


def _cfg(c, settings, who="admin-1"):
    r = c.post(
        "/admin/org-config",
        headers=demo(who),
        json={"settings": settings, "accepted_by_name": "A B", "accepted_by_title": "CMO", "attestation": True},
    )
    assert r.status_code == 200, r.text
    return r.json()


def _events(c):
    with c.app.state.db.SessionLocal() as s:
        return [(e.actor_id, e.action, e.outcome) for e in s.scalars(select(AuditEvent).order_by(AuditEvent.id))]


def _msg_count(c):
    with c.app.state.db.SessionLocal() as s:
        return s.scalar(select(func.count()).select_from(Message))


def _thread(c, body="Hi, how are you feeling after the visit?"):
    r = c.post(
        "/messages/threads", headers=demo("provider-1"), json={"patient_id": "patient-1", "subject": "s", "body": body}
    )
    tid = r.json()["id"]
    c.post(f"/messages/threads/{tid}/messages", headers=demo("patient-1"), json={"body": "Knee still sore at night."})
    return tid


ON = {"features": {"ai_staff_assist": True}, "patient_ai_opt_out_default": False}


@pytest.fixture()
def fake():
    return ai.FakeProvider("Thanks for letting us know. Is the swelling better or worse than last week?")


@pytest.fixture()
def ai_client(fake):
    with build(make_settings(staffmissive_ai_enabled=True, staffmissive_ai_provider="fake")) as c:
        c.app.state.ai_provider = fake
        yield c


def _suggest(c, tid, who="provider-1", **body):
    return c.post(f"/staff/ai/threads/{tid}/reply-suggestion", headers=demo(who), json=body)


# ---------------------------------------------------------------- off by default
def test_off_by_default_everywhere(client):
    s = make_settings()
    assert s.staffmissive_ai_enabled is False and s.staffmissive_ai_provider == "local"
    assert s.staffmissive_ai_base_url.startswith("http://127.0.0.1")
    st = client.get("/staff/ai/status", headers=demo("provider-1")).json()
    assert st["ai_features"] == "disabled" and st["deployment_enabled"] is False and st["org_enabled"] is False
    tid = _thread(client)
    assert _suggest(client, tid).status_code == 404
    assert client.post(f"/staff/ai/threads/{tid}/summary", headers=demo("provider-1")).status_code == 404
    _cfg(client, ON)  # org opt-in alone is not enough: deployment switch is off
    assert _suggest(client, tid).status_code == 404
    cfg = client.get("/admin/org-config", headers=demo("admin-1")).json()
    assert cfg["ai_features"]["ai_features"] == "disabled" and cfg["settings"]["features"]["ai_staff_assist"] is True


def test_deployment_on_but_org_off(ai_client, fake):
    tid = _thread(ai_client)
    assert _suggest(ai_client, tid).status_code == 404
    assert ai_client.get("/staff/ai/status", headers=demo("patient-1")).status_code == 403
    st = ai_client.get("/staff/ai/status", headers=demo("nurse-1")).json()
    assert st["deployment_enabled"] is True and st["org_enabled"] is False and st["ai_features"] == "disabled"
    assert fake.calls == []


def test_admin_screen_and_openapi_and_log_show_ai(ai_client, capsys):
    _cfg(ai_client, ON)
    cfg = ai_client.get("/admin/org-config", headers=demo("admin-1")).json()["ai_features"]
    assert cfg["ai_features"] == "enabled" and cfg["staff_side_only"] is True and cfg["label"] == ai.AI_LABEL
    assert "books or changes appointments" in cfg["never"]
    desc = ai_client.get("/openapi.json").json()["info"]["description"]
    assert "AI features: ENABLED (staff-side only" in desc
    with build(make_settings(staffmissive_ai_enabled=True, staffmissive_ai_provider="fake")):
        pass
    assert "ai_features=ENABLED staff_side_only provider=fake" in capsys.readouterr().out
    with build() as c:
        assert "AI features: disabled" in c.get("/openapi.json").json()["info"]["description"]
    assert "ai_features=disabled" in capsys.readouterr().out


# ---------------------------------------------------------------- suggestions
def test_reply_suggestion_is_labelled_draft_and_never_sent(ai_client, fake):
    _cfg(ai_client, ON)
    tid = _thread(ai_client)
    before = _msg_count(ai_client)
    r = _suggest(ai_client, tid, instruction="keep it short")
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["label"] == "AI-drafted \u2014 review before sending" and b["status"] == "draft"
    assert b["sent"] is False and b["ai_generated"] is True and b["suggestion"].startswith("Thanks")
    assert b["messages_used"] == 2 and "keep it short" in fake.calls[0][1]
    assert "[patient] Knee still sore" in fake.calls[0][1]
    assert _msg_count(ai_client) == before  # nothing was sent
    assert ("provider-1", "ai.reply_suggestion", "success") in _events(ai_client)
    # The clinician edits and sends via the normal reply path; warnings stay rule-based.
    sent = ai_client.post(f"/messages/threads/{tid}/messages", headers=demo("provider-1"), json={"body": "Edited."})
    assert sent.status_code == 200 and sent.json()["warnings"] == []


def test_summary_for_care_team(ai_client, fake):
    _cfg(ai_client, ON)
    tid = _thread(ai_client)
    fake.reply = "- Patient reports night knee pain."
    r = ai_client.post(f"/staff/ai/threads/{tid}/summary", headers=demo("provider-1"))
    assert r.status_code == 200
    b = r.json()
    assert b["patient_visible"] is False and b["label"].startswith("AI-generated summary") and b["ai_generated"]
    assert ("provider-1", "ai.thread_summary", "success") in _events(ai_client)


@pytest.mark.parametrize(
    "text",
    [
        "Take 400 mg of ibuprofen.",
        "Increase your dose of lisinopril.",
        "Use 2 puffs twice a day.",
        "Take it bid.",
        "You can stop the medication tomorrow.",
    ],
)
def test_dosing_suggestions_are_withheld(ai_client, fake, text):
    _cfg(ai_client, ON)
    tid = _thread(ai_client)
    fake.reply = text
    b = _suggest(ai_client, tid).json()
    assert b["suggestion"] is None and b["withheld_reason"] == "possible_dosing_instructions"
    assert ("provider-1", "ai.reply_suggestion", "withheld_possible_dosing_instructions") in _events(ai_client)


def test_dosing_detector_no_false_positive_on_plain_text():
    for ok in ["How is your knee today?", "Please call the clinic to discuss your medication.", "Take care."]:
        assert not ai.contains_dosing(ok), ok


# ---------------------------------------------------------------- least privilege / visibility
@pytest.mark.parametrize("who", ["frontdesk-1", "admin-1", "patient-1"])
def test_non_clinical_roles_cannot_use_ai(ai_client, fake, who):
    _cfg(ai_client, ON)
    tid = _thread(ai_client)
    assert _suggest(ai_client, tid, who=who).status_code == 403
    assert ai_client.post(f"/staff/ai/threads/{tid}/summary", headers=demo(who)).status_code == 403
    assert fake.calls == []


def test_staff_without_thread_access_get_404_and_ai_sees_nothing(ai_client, fake):
    _cfg(ai_client, ON)
    tid = _thread(ai_client)
    for who in ("provider-2", "nurse-1"):  # same org, not this thread's clinician
        assert _suggest(ai_client, tid, who=who).status_code == 404
    _cfg(ai_client, ON, who="admin-9")
    assert _suggest(ai_client, tid, who="provider-9").status_code == 404  # other org
    assert fake.calls == []
    assert ("provider-2", "thread.access", "denied") in _events(ai_client)


def test_org_can_remove_ai_capability(ai_client, fake):
    _cfg(ai_client, {**ON, "role_restrictions": {"provider": ["ai.assist"]}})
    tid = _thread(ai_client)
    assert _suggest(ai_client, tid).status_code == 403
    assert fake.calls == []


def test_sensitive_messages_excluded_by_default(ai_client, fake):
    _cfg(ai_client, ON)
    tid = _thread(ai_client)
    ai_client.post(
        f"/messages/threads/{tid}/messages",
        headers=demo("provider-1"),
        json={"body": "SECRET-SENSITIVE-RESULT discussed", "sensitive": True},
    )
    b = _suggest(ai_client, tid).json()
    assert b["sensitive_messages_excluded"] == 1 and "SECRET-SENSITIVE-RESULT" not in fake.calls[-1][1]
    _cfg(ai_client, {**ON, "ai_include_sensitive_messages": True})
    _suggest(ai_client, tid)
    assert "SECRET-SENSITIVE-RESULT" in fake.calls[-1][1]


def test_patient_preference_and_org_default(ai_client, fake):
    _cfg(ai_client, {"features": {"ai_staff_assist": True}})  # patient_ai_opt_out_default stays true
    tid = _thread(ai_client)
    r = _suggest(ai_client, tid)
    assert r.status_code == 403 and "not allowed AI" in r.json()["detail"]
    assert fake.calls == []
    assert ("provider-1", "ai.reply_suggestion", "patient_opted_out") in _events(ai_client)
    assert (
        ai_client.post("/patient/ai-preference", headers=demo("patient-1"), json={"allowed": True}).status_code == 200
    )
    assert _suggest(ai_client, tid).status_code == 200
    _cfg(ai_client, ON)
    ai_client.post("/patient/ai-preference", headers=demo("patient-1"), json={"allowed": False})
    assert _suggest(ai_client, tid).status_code == 403  # explicit patient choice beats org default
    assert (
        ai_client.post("/patient/ai-preference", headers=demo("provider-1"), json={"allowed": True}).status_code == 403
    )


def test_delegated_tokens_cannot_use_ai(ai_client, fake):
    from .conftest import bearer

    _cfg(ai_client, ON)
    tid = _thread(ai_client)
    h = bearer("sub-provider-1", extra={"act": {"sub": "bot"}})
    assert ai_client.post(f"/staff/ai/threads/{tid}/reply-suggestion", headers=h, json={}).status_code == 403
    assert fake.calls == []


def test_redacted_and_empty_threads(ai_client, fake):
    _cfg(ai_client, ON)
    tid = _thread(ai_client)
    with ai_client.app.state.db.SessionLocal() as s:
        for m in s.scalars(select(Message).where(Message.thread_id == tid)):
            m.body_ciphertext = None
        s.commit()
    assert _suggest(ai_client, tid).status_code == 409
    assert ai_client.post(f"/staff/ai/threads/{tid}/summary", headers=demo("provider-1")).status_code == 409


def test_empty_output_and_provider_failure(ai_client, fake):
    _cfg(ai_client, ON)
    tid = _thread(ai_client)
    fake.reply = "   "
    assert _suggest(ai_client, tid).json()["withheld_reason"] == "empty"

    class Boom:
        name = "boom"

        def complete(self, system, prompt):
            raise ai.AIProviderError("down")

    ai_client.app.state.ai_provider = Boom()
    assert _suggest(ai_client, tid).status_code == 502
    assert ai_client.post(f"/staff/ai/threads/{tid}/summary", headers=demo("provider-1")).status_code == 502


def test_output_is_escaped(ai_client, fake):
    _cfg(ai_client, ON)
    tid = _thread(ai_client)
    fake.reply = "<script>x</script> Hello"
    assert "<script>" not in (_suggest(ai_client, tid).json()["suggestion"] or "")


# ---------------------------------------------------------------- unchanged decisions (structural guardrails)
def test_presend_warnings_stay_rule_based():
    src = (ROOT / "presend.py").read_text()
    mods = {n.module for n in ast.walk(ast.parse(src)) if isinstance(n, ast.ImportFrom)}
    assert not any(m and "ai" in m.split(".") for m in mods) and "httpx" not in src


def test_ai_code_has_no_actions():
    for name in ("staff_assist.py", "staff_ai_routes.py"):
        tree = ast.parse((ROOT / name).read_text())
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom) and n.module:
                assert n.module.split(".")[-1] not in {"features", "safety", "content", "jobs", "surveys"}, n.module
            if isinstance(n, ast.Name):
                assert n.id not in {"AppointmentRequest", "MessageThread", "Reminder", "ContentAssignment"}
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
                assert n.func.attr not in {"delete"}, name
        src = (ROOT / name).read_text()
        assert '"tools"' not in src and "tool_choice" not in src
    routes = [r.path for r in create_app(make_settings()).routes if "ai" in getattr(r, "path", "").split("/")[1:3]]
    assert all(p.startswith(("/staff/ai/", "/patient/ai-preference")) for p in routes)


def test_ai_never_creates_messages_or_appointments(ai_client, fake):
    _cfg(ai_client, ON)
    tid = _thread(ai_client)
    fake.reply = "I booked you an appointment for Tuesday and sent a video link."
    before = _msg_count(ai_client)
    _suggest(ai_client, tid)
    ai_client.post(f"/staff/ai/threads/{tid}/summary", headers=demo("provider-1"))
    assert _msg_count(ai_client) == before
    reqs = ai_client.get("/front-desk/appointment-requests", headers=demo("frontdesk-1"))
    assert reqs.status_code == 404 or reqs.json() == []


# ---------------------------------------------------------------- config and adapters
def test_hosted_provider_requires_baa():
    with pytest.raises(ConfigError, match="Business Associate Agreement"):
        make_settings(staffmissive_ai_enabled=True, staffmissive_ai_provider="openai").validate_for_startup()
    s = make_settings(
        staffmissive_ai_enabled=True, staffmissive_ai_provider="openai", staffmissive_ai_hosted_baa_confirmed=True
    )
    s.validate_for_startup()
    assert s.ai_effective_base_url == "https://api.openai.com/v1" and "BAA required" in ai.status_log_line(s)
    with pytest.raises(ConfigError):
        make_settings(
            staffmissive_ai_enabled=True, staffmissive_ai_base_url="http://llm:8000/v1"
        ).validate_for_startup()
    s = make_settings(
        staffmissive_ai_enabled=True,
        staffmissive_ai_base_url="http://llm:8000/v1",
        staffmissive_ai_endpoint_on_premises=True,
    )
    s.validate_for_startup()
    assert s.ai_endpoint_is_local and s.ai_effective_base_url == "http://llm:8000/v1"
    with pytest.raises(ConfigError, match="fake"):
        make_settings(
            staffmissive_ai_enabled=True, staffmissive_ai_provider="fake", app_env="staging"
        ).validate_for_startup()


def test_make_provider():
    assert isinstance(ai.make_provider(make_settings(staffmissive_ai_provider="fake")), ai.FakeProvider)
    assert isinstance(ai.make_provider(make_settings()), ai.OpenAICompatibleProvider)
    assert isinstance(ai.make_provider(make_settings(staffmissive_ai_provider="anthropic")), ai.AnthropicProvider)


def _mock(monkeypatch, status, payload, seen):
    def post(url, **kw):
        seen.append({"url": url, **kw})
        return httpx.Response(status, json=payload, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)


def test_openai_compatible_adapter(monkeypatch):
    seen: list = []
    _mock(monkeypatch, 200, {"choices": [{"message": {"content": "hi"}}]}, seen)
    monkeypatch.setenv("CT_KEY", "k")
    s = make_settings(staffmissive_ai_api_key_env="CT_KEY")
    assert ai.OpenAICompatibleProvider(s).complete("s", "p") == "hi"
    assert seen[0]["url"] == "http://127.0.0.1:11434/v1/chat/completions"
    assert seen[0]["headers"] == {"Authorization": "Bearer k"}
    _mock(monkeypatch, 500, {}, seen)
    with pytest.raises(ai.AIProviderError):
        ai.OpenAICompatibleProvider(make_settings()).complete("s", "p")


def test_anthropic_adapter(monkeypatch):
    seen: list = []
    _mock(monkeypatch, 200, {"content": [{"text": "a"}, {"text": "b"}]}, seen)
    s = make_settings(staffmissive_ai_provider="anthropic")
    assert ai.AnthropicProvider(s).complete("s", "p") == "ab"
    assert seen[0]["url"] == "https://api.anthropic.com/v1/messages"
    _mock(monkeypatch, 200, {"x": 1}, seen)
    with pytest.raises(ai.AIProviderError):
        ai.AnthropicProvider(s).complete("s", "p")


def test_provider_built_from_settings_when_not_injected(fake):
    with build(make_settings(staffmissive_ai_enabled=True, staffmissive_ai_provider="fake")) as c:
        _cfg(c, ON)
        tid = _thread(c)
        assert _suggest(c, tid).json()["provider"] == "fake"


@pytest.mark.skipif(
    not os.environ.get("STAFFMISSIVE_AI_LIVE_TEST"), reason="set STAFFMISSIVE_AI_LIVE_TEST=1 + STAFFMISSIVE_AI_*"
)
def test_live_model():  # pragma: no cover - opt-in only
    s = make_settings(staffmissive_ai_enabled=True)
    assert ai.make_provider(s).complete(ai.SYSTEM_PROMPT, ai.build_prompt("summary", [("patient", "Knee hurts.")]))
