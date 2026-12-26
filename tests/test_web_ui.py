# Copyright 2026 Roy Woods
"""Web UI tests: staff and patient pages and flows, object-level authorization negatives, CSRF, headers, XSS."""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from staffmissive.ui import kit
from staffmissive.ui.app import create_ui_app
from tests.conftest import build, demo, make_settings, make_token

BASE = "http://127.0.0.1"


class UI:
    def __init__(self, client: TestClient) -> None:
        self.c = client
        self.csrf = ""

    def get(self, path: str, **kw: Any) -> Any:
        r = self.c.get(path, follow_redirects=False, **kw)
        m = re.search(r'name="csrf" value="([^"]+)"', r.text)
        if m:
            self.csrf = m.group(1)
        return r

    def post(self, path: str, data: dict[str, str] | None = None, csrf: bool = True, **kw: Any) -> Any:
        payload = dict(data or {})
        if csrf:
            payload.setdefault("csrf", self.csrf)
        headers = {"Origin": BASE, "Sec-Fetch-Site": "same-origin"} | kw.pop("headers", {})
        return self.c.post(path, data=payload, headers=headers, follow_redirects=False, **kw)


@pytest.fixture
def api() -> Iterator[TestClient]:
    with build() as c:
        yield c


@pytest.fixture
def ui(api: TestClient) -> Iterator[Callable[..., UI]]:
    clients: list[TestClient] = []

    def make(person: str | None = None) -> UI:
        client = TestClient(create_ui_app(api_app=api.app), base_url=BASE)
        clients.append(client)
        u = UI(client)
        if person:
            r = u.post("/login", {"mode": "dev", "user": person}, csrf=False)
            assert r.status_code == 303, r.text
            u.get("/")
        return u

    yield make
    for c in clients:
        c.close()


def _assign(u: UI, patient: str = "patient-1", instrument: str = "wellbeing-demo", idem: str | None = None) -> Any:
    page = u.get(f"/patients/{patient}")
    key = idem or re.search(r'name="idempotency_key" value="([^"]+)"', page.text).group(1)  # type: ignore[union-attr]
    return u.post(f"/patients/{patient}/assign", {"instrument_id": instrument, "idempotency_key": key, "due_date": ""})


def _first_assignment(u: UI) -> int:
    m = re.search(r'href="/my/surveys/(\d+)"', u.get("/my/surveys").text)
    assert m
    return int(m.group(1))


def test_login_page_headers_and_redirects(ui: Callable[..., UI]) -> None:
    u = ui()
    r = u.get("/login")
    assert r.status_code == 200 and "Demo person id" in r.text and "<script" not in r.text
    assert "script-src" not in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "DENY"
    css = u.get("/static/ui.css")
    assert "https://" not in css.text and "http://" not in css.text
    assert u.get("/worklist").headers["location"] == "/login"
    assert u.post("/login", {"mode": "dev", "user": "nobody"}, csrf=False).status_code == 401
    assert u.post("/login", {"token": "garbage"}, csrf=False).status_code == 401


def test_oidc_token_login(ui: Callable[..., UI]) -> None:
    u = ui()
    r = u.post("/login", {"token": make_token("sub-provider-1")}, csrf=False)
    assert r.status_code == 303 and "HttpOnly" in r.headers["set-cookie"]
    page = u.get("/")
    assert "provider-1" in page.text and "patients in my care" in page.text


def test_demo_identity_hidden_when_disabled() -> None:
    with build(make_settings(staffmissive_allow_demo_identity=False)) as api:
        client = TestClient(create_ui_app(api_app=api.app), base_url=BASE)
        assert "Demo person id" not in client.get("/login").text
        r = client.post("/login", data={"mode": "dev", "user": "provider-1"}, headers={"Origin": BASE})
        assert r.status_code == 401


def test_staff_assigns_survey_and_patient_responds(ui: Callable[..., UI], caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    provider, patient = ui("provider-1"), ui("patient-1")
    assert "patient-1" in provider.get("/patients").text and "patient-2" not in provider.get("/patients").text
    page = provider.get("/patients/patient-1")
    assert page.status_code == 200 and "Assign a survey" in page.text
    key = re.search(r'name="idempotency_key" value="([^"]+)"', page.text).group(1)  # type: ignore[union-attr]
    assert _assign(provider, idem=key).status_code == 303
    assert "Survey assigned." in provider.get("/patients/patient-1").text
    _assign(provider, idem=key)  # double submit is idempotent
    assert "repeat submission ignored" in provider.get("/worklist").text

    aid = _first_assignment(patient)
    form = patient.get(f"/my/surveys/{aid}")
    assert form.status_code == 200 and 'name="q_q1"' in form.text
    saved = patient.post(f"/my/surveys/{aid}", {"action": "save", "q_q1": "2"})
    assert saved.status_code == 200 and "1 of 2 answered" in saved.text
    assert patient.post(f"/my/surveys/{aid}", {"action": "submit", "q_q1": "2"}).status_code == 400
    assert patient.post(f"/my/surveys/{aid}", {"action": "submit", "q_q1": "2", "q_q2": "3"}).status_code == 400
    done = patient.post(f"/my/surveys/{aid}", {"action": "submit", "q_q1": "2", "q_q2": "3", "confirm": "yes"})
    assert done.status_code == 200 and "Score: 5" in done.text
    assert "completed" in patient.get("/my/surveys").text

    work = provider.get("/worklist")
    assert f"/assignments/{aid}/result" in work.text
    result = provider.get(f"/assignments/{aid}/result")
    assert result.status_code == 200 and "patient-reported, not reviewed" in result.text
    assert provider.get(f"/assignments/{aid}/result").text.count("reviewed") >= 1
    server_logs = " ".join(
        r.getMessage() + str(getattr(r, "__dict__", {}))
        for r in caplog.records
        if r.name.startswith(("webui", "staffmissive", "httpx")) and not r.name.startswith("httpx2")
    )
    assert "Synthetic" not in server_logs and "q_q1" not in server_logs


def test_crisis_answer_alerts_care_team(ui: Callable[..., UI]) -> None:
    provider, patient = ui("provider-1"), ui("patient-1")
    assert _assign(provider, instrument="phq-9").status_code == 303
    aid = _first_assignment(patient)
    answers = {f"q_q{i}": "1" for i in range(1, 10)} | {"action": "submit", "confirm": "yes"}
    out = patient.post(f"/my/surveys/{aid}", answers)
    assert out.status_code == 200 and "988" in out.text and "care team has been notified" in out.text
    assert "Score" not in out.text  # validated instruments are not interpreted for patients
    work = provider.get("/worklist")
    assert "self harm item" in work.text and "urgent" in work.text
    alert = int(re.search(r"/alerts/(\d+)/acknowledge", work.text).group(1))  # type: ignore[union-attr]
    assert provider.post(f"/alerts/{alert}/acknowledge").status_code == 400  # confirmation required
    assert provider.post(f"/alerts/{alert}/acknowledge", {"confirm": "yes"}).status_code == 303
    assert "No alerts." in provider.get("/worklist").text
    assert "acknowledged" in provider.get("/worklist?all=1").text
    trend = provider.get("/patients/patient-1")
    assert "PHQ-9 trend" in trend.text
    other = ui("provider-2")
    other.get("/worklist")
    assert other.post(f"/alerts/{alert}/acknowledge", {"confirm": "yes"}).status_code == 404


def test_cancel_and_patient_idor(ui: Callable[..., UI]) -> None:
    provider = ui("provider-1")
    _assign(provider)
    work = provider.get("/worklist")
    aid = int(re.search(r"/assignments/(\d+)/cancel", work.text).group(1))  # type: ignore[union-attr]
    other_patient = ui("patient-2")
    assert other_patient.get(f"/my/surveys/{aid}").status_code == 404
    other_patient.get("/my/surveys")
    assert other_patient.post(f"/my/surveys/{aid}", {"action": "save", "q_q1": "1"}).status_code == 404
    other_provider = ui("provider-2")
    assert other_provider.get("/patients/patient-1").status_code == 404
    assert other_provider.get(f"/assignments/{aid}/result").status_code == 404
    other_provider.get("/worklist")
    assert other_provider.post(f"/assignments/{aid}/cancel", {"confirm": "yes"}).status_code == 404
    assert (
        other_provider.post(
            "/patients/patient-1/assign", {"instrument_id": "phq-9", "idempotency_key": "x" * 10}
        ).status_code
        == 404
    )
    assert provider.post(f"/assignments/{aid}/cancel").status_code == 400
    assert provider.post(f"/assignments/{aid}/cancel", {"confirm": "yes"}).status_code == 303
    assert "cancelled" in provider.get("/worklist").text
    assert provider.post(f"/assignments/{aid}/cancel", {"confirm": "yes"}).status_code == 409
    assert (
        provider.post("/patients/patient-1/assign", {"instrument_id": "", "idempotency_key": "x" * 10}).status_code
        == 400
    )
    assert (
        provider.post(
            "/patients/patient-1/assign", {"instrument_id": "bad id!", "idempotency_key": "x" * 10}
        ).status_code
        == 400
    )
    future = provider.post(
        "/patients/patient-1/assign", {"instrument_id": "gad-7", "idempotency_key": "y" * 10, "due_date": "2099-01-01"}
    )
    assert future.status_code == 303
    past = provider.post(
        "/patients/patient-1/assign", {"instrument_id": "gad-7", "idempotency_key": "z" * 10, "due_date": "2001-01-01"}
    )
    assert past.status_code == 400 and "future" in past.text


def test_messages_escape_once_and_thread_idor(ui: Callable[..., UI]) -> None:
    provider, patient = ui("provider-1"), ui("patient-1")
    provider.get("/patients/patient-1")
    r = provider.post(
        "/messages/new",
        {"patient_id": "patient-1", "subject": "Hi & <b>bye</b>", "body": "Synthetic <script>x</script> note"},
    )
    assert r.status_code == 303
    tid = int(r.headers["location"].rsplit("/", 1)[1])
    page = patient.get(f"/messages/{tid}")
    assert page.status_code == 200
    assert "<script>" not in page.text and "&amp;lt;" not in page.text
    assert "Hi &amp;" in page.text
    assert "Hi &amp;" in patient.get("/messages").text
    assert patient.post(f"/messages/{tid}/reply", {"body": "Synthetic reply from patient"}).status_code == 303
    assert "Synthetic reply from patient" in provider.get(f"/messages/{tid}").text
    sent = provider.post(
        f"/messages/{tid}/reply", {"body": "Synthetic note mentioning patient-2 by mistake", "sensitive": ""}
    )
    assert sent.status_code == 303
    assert "Advisory" in provider.get(f"/messages/{tid}").text
    assert provider.post(f"/messages/{tid}/reply", {"body": "   "}).status_code == 400
    assert ui("patient-2").get(f"/messages/{tid}").status_code == 404
    stranger = ui("provider-2")
    assert stranger.get(f"/messages/{tid}").status_code == 404
    stranger.get("/messages")
    assert stranger.post("/messages/new", {"patient_id": "patient-1", "subject": "x", "body": "y"}).status_code == 404


def test_admin_care_relationships(ui: Callable[..., UI]) -> None:
    admin = ui("admin-1")
    page = admin.get("/admin/relationships")
    assert page.status_code == 200 and "provider-1" in page.text and "patient-9" not in page.text
    assert (
        admin.post("/admin/relationships/new", {"provider_id": "provider-2", "patient_id": "patient-1"}).status_code
        == 303
    )
    assert (
        admin.post("/admin/relationships/new", {"provider_id": "provider-2", "patient_id": "patient-1"}).status_code
        == 409
    )
    assert (
        admin.post("/admin/relationships/new", {"provider_id": "provider-9", "patient_id": "patient-1"}).status_code
        == 404
    )
    assert "patient-1" in ui("provider-2").get("/patients").text
    rel = int(re.findall(r"/admin/relationships/(\d+)/end", admin.get("/admin/relationships").text)[-1])
    assert admin.post(f"/admin/relationships/{rel}/end").status_code == 400
    assert admin.post(f"/admin/relationships/{rel}/end", {"confirm": "yes"}).status_code == 303
    assert "ended" in admin.get("/admin/relationships?all=1").text
    assert ui("provider-2").get("/patients/patient-1").status_code == 404  # access ends with the relationship
    other_org = ui("admin-9")
    other_org.get("/admin/relationships")
    assert other_org.post("/admin/relationships/1/end", {"confirm": "yes"}).status_code == 404
    assert "active care relationships" in admin.get("/").text


@pytest.mark.parametrize(
    ("person", "path", "status"),
    [
        ("patient-1", "/worklist", 403),
        ("patient-1", "/patients", 403),
        ("patient-1", "/admin/relationships", 403),
        ("provider-1", "/admin/relationships", 403),
        ("provider-1", "/my/surveys", 403),
        ("provider-1", "/my/notices", 403),
        ("frontdesk-1", "/patients", 403),
        ("frontdesk-1", "/messages", 403),
        ("admin-1", "/patients", 403),
        ("nurse-1", "/admin/relationships", 403),
        ("nurse-1", "/my/surveys/1", 403),
        ("provider-1", "/patients/patient-9", 404),
        ("provider-1", "/messages/0", 404),
        ("provider-1", "/assignments/abc/result", 404),
    ],
)
def test_role_negatives(ui: Callable[..., UI], person: str, path: str, status: int) -> None:
    assert ui(person).get(path).status_code == status


def test_overviews_and_notices(ui: Callable[..., UI]) -> None:
    assert "open surveys" in ui("patient-1").get("/").text
    assert ui("patient-1").get("/my/notices").status_code == 200
    desk = ui("frontdesk-1").get("/")
    assert "open alerts" in desk.text and "Appointment requests" in desk.text
    assert ui("nurse-1").get("/worklist").status_code == 200


def test_csrf_host_and_body_limits(ui: Callable[..., UI]) -> None:
    u = ui("admin-1")
    u.get("/admin/relationships")
    form = {"provider_id": "provider-2", "patient_id": "patient-1"}
    assert u.post("/admin/relationships/new", form | {"csrf": "forged"}).status_code == 403
    assert u.post("/admin/relationships/new", form, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert u.c.get("/", headers={"Host": "attacker.example"}).status_code == 400
    big = u.c.post(
        "/admin/relationships/new",
        content=b"a=" + b"x" * (kit.MAX_FORM_BYTES + 1),
        headers={"Content-Type": "application/x-www-form-urlencoded", "Origin": BASE},
    )
    assert big.status_code == 413
    assert u.post("/logout").status_code == 303
    assert u.get("/").headers["location"] == "/login"


def test_read_endpoints_are_authorized(api: TestClient) -> None:
    assert api.get("/me", headers=demo("nurse-1")).json()["role"] == "nurse"
    assert api.get("/me").status_code == 401
    assert api.get("/provider/instruments", headers=demo("patient-1")).status_code == 403
    assert {i["id"] for i in api.get("/provider/instruments", headers=demo("provider-1")).json()} >= {"phq-9"}
    assert api.get("/provider/assignments", headers=demo("patient-1")).status_code == 403
    assert api.get("/provider/assignments", headers=demo("nurse-1")).json() == []
    assert api.get("/admin/care-relationships", headers=demo("provider-1")).status_code == 403
    rels = api.get("/admin/care-relationships", headers=demo("admin-9")).json()
    assert [r["patient_id"] for r in rels] == ["patient-9"]
    assert api.get("/admin/people", headers=demo("provider-1")).status_code == 403
    people = api.get("/admin/people", headers=demo("admin-1")).json()
    assert "patient-9" not in {p["id"] for p in people} and "admin-1" not in {p["id"] for p in people}
    assert {p["role"] for p in api.get("/admin/people?role=patient", headers=demo("admin-1")).json()} == {"patient"}
    assert api.get("/admin/people?role=admin", headers=demo("admin-1")).status_code == 422


def test_cli_refuses_public_bind(monkeypatch: pytest.MonkeyPatch) -> None:
    from staffmissive.ui import __main__ as cli

    assert cli.main(["--host", "0.0.0.0"]) == 2  # noqa: S104 - asserting the refusal
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: calls.append(kw))
    monkeypatch.setattr("staffmissive.ui.app.create_ui_app", lambda **kw: object())
    assert cli.main([]) == 0 and calls[0]["host"] == "127.0.0.1" and calls[0]["port"] == 8101
