# Copyright 2026 Roy Woods
"""staffmissive AI adapter: staff-only OIDC auth, org + care-relationship scoping, read-only. Synthetic data only."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from starlette.testclient import TestClient as StarletteClient

from staffmissive.ai.__main__ import main as ai_main
from staffmissive.ai.adapter import StaffmissiveTools, build, readonly_engine
from staffmissive.ai.killswitch import EXIT_DISABLED, AIDisabledError
from staffmissive.ai.tools import Principal, ToolError
from staffmissive.ai.web import create_app as create_ai_app
from staffmissive.db import Base
from staffmissive.main import create_app
from staffmissive.models import AppointmentRequest, CareAlert, HomeReading
from staffmissive.seed import seed_demo
from tests.conftest import FetchCounter, assign, demo, jwks_doc, make_settings, make_token

NOW = datetime(2030, 1, 1, tzinfo=UTC)


def staff(person: str, role: str = "analyst") -> Principal:
    return Principal(f"ct:{person}", role, "test")


@pytest.fixture(autouse=True)
def _ai_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests exercise the enabled layer; the disabled default is tested below and in test_ai_kill_switch.py."""
    monkeypatch.setenv("REPO_AI_ENABLED", "1")
    monkeypatch.delenv("REPO_AI_DISABLED", raising=False)


@pytest.fixture
def world(tmp_path: Path) -> dict[str, Any]:
    url = f"sqlite:///{tmp_path / 'ct.db'}"
    settings = make_settings(staffmissive_database_url=url)
    app = create_app(settings, jwks_fetcher=FetchCounter(jwks_doc()))
    Base.metadata.create_all(app.state.db.engine)
    with app.state.db.SessionLocal() as s:
        seed_demo(s, settings)
    from fastapi.testclient import TestClient

    with TestClient(app) as c:
        aid = assign(c, due_at=(datetime.now(UTC) + timedelta(days=3)).isoformat()).json()["id"]
        r = c.post(f"/assignments/{aid}/responses", headers=demo("patient-1"), json={"answers": {"q1": 3, "q2": 4}})
        assert r.status_code == 200, r.text
        assign(c, key="assign-0002", due_at=(datetime.now(UTC) + timedelta(days=1)).isoformat())
    with app.state.db.SessionLocal() as s:
        s.add_all(
            [
                AppointmentRequest(organization_id="clinic-1", patient_id="patient-1", preferred_window="morning"),
                AppointmentRequest(organization_id="clinic-2", patient_id="patient-9", preferred_window="evening"),
                CareAlert(
                    organization_id="clinic-1",
                    kind="result_submitted",
                    priority="high",
                    patient_id="patient-1",
                    recipient_id="provider-1",
                    ref="r:1",
                    detail_json='{"score": 7}',
                ),
                HomeReading(
                    organization_id="clinic-1",
                    patient_id="patient-1",
                    kind="bp",
                    value_ciphertext=b"synthetic-ciphertext",
                    unit="mmHg",
                    measured_at=datetime.now(UTC),
                ),
            ]
        )
        s.commit()
    app.state.db.engine.dispose()
    return {
        "url": url,
        "db": tmp_path / "ct.db",
        "settings": settings,
        "aid": aid,
        "env": {"REPO_AI_ENABLED": "1", "REPO_AI_AUDIT_LOG": str(tmp_path / "ai-audit.jsonl")},
    }


def runtime(world: dict[str, Any]) -> Any:
    return build(world["env"], world["settings"], FetchCounter(jwks_doc()))


def test_tools_are_scoped_and_read_only(world: dict[str, Any]) -> None:
    before = hashlib.sha256(world["db"].read_bytes()).hexdigest()
    reg = runtime(world).registry
    overview = reg.call(staff("admin-1", "viewer"), "org_overview", {})
    assert overview["organization_id"] == "clinic-1" and overview["open_appointment_requests"] == 1
    assert overview["assignments_by_status"] == {"assigned": 1, "completed": 1}
    assert overview["responses_not_reviewed"] == 1 and overview["home_readings_not_reviewed"] == 1
    assert overview["open_care_alerts_by_priority"] == {"high": 1}
    assert {i["id"] for i in reg.call(staff("admin-1", "viewer"), "instrument_catalog", {})} >= {"phq-9", "gad-7"}
    queue = reg.call(staff("frontdesk-1", "viewer"), "callback_queue", {})
    assert [q["patient_id"] for q in queue] == ["patient-1"]  # clinic-2 request not visible
    work = reg.call(staff("provider-1"), "my_worklist", {})
    assert work["open_alerts"][0]["kind"] == "result_submitted"
    assert work["patients"] == [
        {
            "patient_id": "patient-1",
            "open_assignments": 1,
            "overdue_assignments": 0,
            "responses_not_reviewed": 1,
            "home_readings_not_reviewed": 1,
        }
    ]
    status = reg.call(staff("provider-1"), "patient_status", {"patient_id": "patient-1"})
    done = next(a for a in status["assignments"] if a["id"] == world["aid"])
    assert done["status"] == "completed" and done["reviewed"] is False and done["submitted_at"]
    assert status["open_callback_requests"] == [
        {"preferred_window": "morning", "created_at": status["open_callback_requests"][0]["created_at"]}
    ]
    blob = json.dumps([overview, work, status])
    for secret in ("score", "q1", "synthetic-ciphertext", "sub-provider-1"):
        assert secret not in blob
    assert hashlib.sha256(world["db"].read_bytes()).hexdigest() == before


def test_care_relationship_capability_and_identity_checks(world: dict[str, Any]) -> None:
    reg = runtime(world).registry
    with pytest.raises(ToolError):
        reg.call(staff("provider-2"), "patient_status", {"patient_id": "patient-1"})  # not in their care
    with pytest.raises(ToolError):
        reg.call(staff("provider-1"), "patient_status", {"patient_id": "patient-9"})  # other organization
    with pytest.raises(ToolError):
        reg.call(staff("provider-1"), "callback_queue", {})  # providers lack appointments.manage
    with pytest.raises(ToolError):
        reg.call(staff("patient-1"), "org_overview", {})  # patients are never staff
    with pytest.raises(ToolError):
        reg.call(Principal("ops", "analyst", "test"), "my_worklist", {})  # AI-only token, no staffmissive person
    with pytest.raises(ToolError, match="analyst"):
        reg.call(staff("frontdesk-1", "viewer"), "patient_status", {"patient_id": "patient-1"})


def test_readonly_engine(world: dict[str, Any], tmp_path: Path) -> None:
    with Session(readonly_engine(world["url"])) as db, pytest.raises(OperationalError):
        db.execute(text("DELETE FROM reminders"))
    pg = readonly_engine("postgresql+psycopg://reader@localhost/staffmissive")
    assert pg.get_execution_options()["postgresql_readonly"] is True
    with pytest.raises(ValueError, match="sqlite or postgresql"):
        readonly_engine("mysql://x/y")
    broken = StaffmissiveTools(readonly_engine(f"sqlite:///{tmp_path / 'empty.db'}"), clock=lambda: NOW)
    with pytest.raises(LookupError):
        broken.instrument_catalog({})


def test_oidc_tokens_map_to_staff_roles(world: dict[str, Any]) -> None:
    web = StarletteClient(create_ai_app(runtime(world)), base_url="http://127.0.0.1")

    def who(sub: str, **kw: Any) -> Any:
        return web.get("/api/tools", headers={"Authorization": f"Bearer {make_token(sub, **kw)}"})

    assert who("sub-provider-1").json() | {"tools": None} == {
        "principal": "ct:provider-1",
        "role": "analyst",
        "tools": None,
    }
    assert who("sub-frontdesk-1").json()["role"] == "viewer"
    assert who("sub-patient-1").status_code == 401
    assert who("sub-unknown").status_code == 401
    assert who("sub-provider-1", extra={"org_id": "clinic-2"}).status_code == 401
    assert who("sub-provider-1", aud="someone-else").status_code == 401
    off = build(world["env"], make_settings(staffmissive_oidc_jwks_url=""))
    assert off.tokens.configured is False


def test_entry_point(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("STAFFMISSIVE_AI_DATABASE_URL", world["url"])
    monkeypatch.setattr("staffmissive.ai.adapter.get_settings", lambda: world["settings"])
    assert ai_main(["tools"]) == 0
    assert "patient_status" in capsys.readouterr().out


@pytest.mark.parametrize(
    "env",
    [
        {},
        {
            "REPO_AI_ENABLED": "1",
            "REPO_AI_DISABLED": "1",
            "REPO_AI_BASE_URL": "http://127.0.0.1:9/v1",
            "REPO_AI_MODEL": "m",
        },
    ],
)
def test_kill_switch_stops_adapter_before_database_and_jwks(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], env: dict[str, str]
) -> None:
    import staffmissive.ai.adapter as adapter

    engines: list[str] = []
    monkeypatch.setattr(adapter, "readonly_engine", lambda url: engines.append(url))
    fetcher = FetchCounter(jwks_doc())
    with pytest.raises(AIDisabledError):
        build(env, make_settings(), fetcher)
    monkeypatch.delenv("REPO_AI_ENABLED")
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    for argv in (["mcp"], ["web"], ["tools"]):
        assert ai_main(argv) == EXIT_DISABLED
    assert "AI access is disabled" in capsys.readouterr().err
    assert engines == [] and fetcher.calls == 0


def test_main_application_exposes_no_ai_routes(client: Any) -> None:
    paths = {getattr(route, "path", "") for route in client.app.routes}
    assert not {p for p in paths if p.startswith(("/api/chat", "/api/tools", "/mcp"))}
    assert client.post("/api/chat", json={"message": "hi"}).status_code == 404
    assert client.post("/mcp", json={}).status_code == 404
