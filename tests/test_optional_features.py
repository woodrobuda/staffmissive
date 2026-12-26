"""Optional features: off by default; behavior once an org enables them."""

from __future__ import annotations

import base64
import struct
import zlib
from datetime import timedelta

import pytest
from sqlalchemy import select

from staffmissive import files
from staffmissive.db import utcnow
from staffmissive.jobs import run_sweeps
from staffmissive.models import AuditEvent, BreakGlassGrant

from .conftest import build, demo, make_settings


def _cfg(c, settings, who="admin-1"):
    r = c.post(
        "/admin/org-config",
        headers=demo(who),
        json={"settings": settings, "accepted_by_name": "A B", "accepted_by_title": "CMO", "attestation": True},
    )
    assert r.status_code == 200, r.text


def _actions(c):
    with c.app.state.db.SessionLocal() as s:
        return [e.action for e in s.scalars(select(AuditEvent).order_by(AuditEvent.id)).all()]


def _thread(c, who="provider-1", patient="patient-1"):
    r = c.post("/messages/threads", headers=demo(who), json={"patient_id": patient, "subject": "s", "body": "b"})
    return r.json()["id"]


def _png(extra_text=True):
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0)
    body = chunk(b"IHDR", ihdr)
    if extra_text:
        body += chunk(b"tEXt", b"Author\x00Jane Patient") + chunk(b"eXIf", b"GPS-DATA")
    body += chunk(b"IDAT", zlib.compress(b"\x00\x00")) + chunk(b"IEND", b"")
    return files.PNG_SIG + body


def _jpeg():
    seg = lambda m, d: b"\xff" + bytes([m]) + struct.pack(">H", len(d) + 2) + d  # noqa: E731
    return (
        b"\xff\xd8"
        + seg(0xE0, b"JFIF\x00\x01\x01")
        + seg(0xE1, b"Exif\x00\x00GPS 40.7N")
        + seg(0xFE, b"comment by device")
        + seg(0xDB, b"\x00" * 65)
        + b"\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00"
        + b"\x12\x34"
        + b"\xff\xd9"
    )


# ---------------------------------------------------------------- default OFF
OFF_ROUTES = [
    ("post", "/break-glass", "provider-1", {"patient_id": "patient-2", "reason": "x" * 30}),
    ("get", "/patient/video-visit", "patient-1", None),
    ("post", "/patient/feedback", "patient-1", {"body": "hello"}),
    (
        "post",
        "/patient/readings",
        "patient-1",
        {"kind": "heart_rate", "value": 70, "measured_at": "2026-01-01T00:00:00Z"},
    ),
    ("post", "/patient/appointment-requests", "patient-1", {}),
    ("post", "/provider/patients/patient-1/care-plan-reminders", "provider-1", {"template": "check_app"}),
    ("get", "/provider/patients/patient-1/readings", "provider-1", None),
]


@pytest.mark.parametrize(("method", "path", "who", "body"), OFF_ROUTES)
def test_optional_features_off_by_default(client, method, path, who, body):
    r = getattr(client, method)(path, headers=demo(who), **({"json": body} if body is not None else {}))
    assert r.status_code == 404 and r.json()["detail"] == "Feature not enabled"


def test_research_export_and_attachments_off_by_default(client):
    _cfg(client, {"privacy_officer_id": "admin-1"})
    assert client.get("/admin/research-export", headers=demo("admin-1")).status_code == 404
    tid = _thread(client)
    r = client.post(
        f"/messages/threads/{tid}/attachments",
        headers=demo("patient-1"),
        json={"content_type": "image/png", "data_b64": base64.b64encode(_png()).decode()},
    )
    assert r.status_code == 404
    assert client.get("/patient/appointments", headers=demo("patient-1")).json() == {
        "mode": "none",
        "books_automatically": False,
    }


# ---------------------------------------------------------------- break-glass
def _bg_enable(c, minutes=60):
    _cfg(c, {"features": {"break_glass": True}, "privacy_officer_id": "admin-1", "break_glass_max_minutes": minutes})


def test_break_glass_requires_reason_is_time_limited_logged_and_reviewed(client):
    _bg_enable(client)
    tid = _thread(client, "provider-2", "patient-2")
    # provider-1 has no relationship with patient-2.
    assert client.get(f"/messages/threads/{tid}/messages", headers=demo("provider-1")).status_code == 404
    assert (
        client.post(
            "/break-glass", headers=demo("provider-1"), json={"patient_id": "patient-2", "reason": "short"}
        ).status_code
        == 422
    )
    for who in ("patient-1", "frontdesk-1", "admin-1"):
        r = client.post("/break-glass", headers=demo(who), json={"patient_id": "patient-2", "reason": "x" * 30})
        assert r.status_code == 403
    assert (
        client.post(
            "/break-glass", headers=demo("provider-1"), json={"patient_id": "patient-9", "reason": "y" * 30}
        ).status_code
        == 404
    )
    r = client.post(
        "/break-glass",
        headers=demo("provider-1"),
        json={"patient_id": "patient-2", "reason": "Patient unresponsive in clinic; covering clinician unavailable"},
    )
    assert r.status_code == 200
    gid = r.json()["grant_id"]
    th = client.get(f"/break-glass/{gid}/threads", headers=demo("provider-1")).json()
    assert th["access"] == "emergency" and th["threads"][0]["messages"][0]["body"] == "b"
    assert client.get(f"/break-glass/{gid}/results", headers=demo("provider-1")).json()["results"] == []
    assert client.get(f"/break-glass/{gid}/results", headers=demo("provider-2")).status_code == 404
    acts = _actions(client)
    assert {"breakglass.grant", "breakglass.read.threads", "breakglass.read.results"} <= set(acts)
    # Privacy officer review queue (alerted).
    assert [a["kind"] for a in client.get("/staff/alerts", headers=demo("admin-1")).json()] == ["break_glass_review"]
    q = client.get("/privacy/break-glass", headers=demo("admin-1")).json()
    assert q[0]["reason"].startswith("Patient unresponsive")
    assert client.get("/privacy/break-glass", headers=demo("provider-1")).status_code == 403
    r = client.post(f"/privacy/break-glass/{gid}/review", headers=demo("admin-1"), json={"outcome": "appropriate"})
    assert r.status_code == 200
    assert (
        client.post(
            f"/privacy/break-glass/{gid}/review", headers=demo("admin-1"), json={"outcome": "appropriate"}
        ).status_code
        == 409
    )
    assert client.get("/privacy/break-glass", headers=demo("admin-1")).json() == []
    # Expiry.
    with client.app.state.db.SessionLocal() as s:
        g = s.get(BreakGlassGrant, gid)
        g.expires_at = utcnow() - timedelta(seconds=1)
        s.commit()
    assert client.get(f"/break-glass/{gid}/results", headers=demo("provider-1")).status_code == 404


def test_break_glass_stops_when_feature_disabled(client):
    _bg_enable(client)
    gid = client.post(
        "/break-glass", headers=demo("provider-1"), json={"patient_id": "patient-2", "reason": "z" * 30}
    ).json()["grant_id"]
    _cfg(client, {})
    assert client.get(f"/break-glass/{gid}/results", headers=demo("provider-1")).status_code == 404


# ---------------------------------------------------------------- appointments
def test_appointments_callback_and_link_never_book(client):
    _cfg(client, {"appointments_mode": "callback"})
    r = client.post("/patient/appointment-requests", headers=demo("patient-1"), json={"preferred_window": "morning"})
    assert r.status_code == 200 and "Nothing has been booked" in r.json()["notice"]
    rows = client.get("/front-desk/appointment-requests", headers=demo("frontdesk-1")).json()
    assert rows[0]["patient_id"] == "patient-1"
    assert client.get("/front-desk/appointment-requests", headers=demo("provider-1")).status_code == 403
    rid = rows[0]["id"]
    assert (
        client.post(
            f"/front-desk/appointment-requests/{rid}/close",
            headers=demo("frontdesk-1"),
            json={"outcome": "called_back"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/front-desk/appointment-requests/{rid}/close",
            headers=demo("frontdesk-1"),
            json={"outcome": "called_back"},
        ).status_code
        == 409
    )
    _cfg(client, {"appointments_mode": "scheduling_link", "scheduling_url": "https://sched.example.org/book"})
    info = client.get("/patient/appointments", headers=demo("patient-1")).json()
    assert info == {
        "mode": "scheduling_link",
        "books_automatically": False,
        "scheduling_url": "https://sched.example.org/book",
    }
    assert client.post("/patient/appointment-requests", headers=demo("patient-1"), json={}).status_code == 404


def test_video_visit_link(client):
    _cfg(client, {"features": {"video_visits": True}, "video_visit_url": "https://video.example.org/room"})
    assert (
        client.get("/patient/video-visit", headers=demo("patient-1")).json()["url"] == "https://video.example.org/room"
    )


# ---------------------------------------------------------------- feedback
def test_feedback_routes_to_contact_and_flags_harm_keywords(client):
    _cfg(client, {"features": {"feedback_channel": True}, "patient_experience_contact_id": "frontdesk-1"})
    r = client.post("/patient/feedback", headers=demo("patient-1"), json={"body": "Parking was confusing"})
    assert "not monitored for emergencies" in r.json()["notice"]
    client.post("/patient/feedback", headers=demo("patient-1"), json={"body": "I was given the wrong medication"})
    alerts = client.get("/staff/alerts", headers=demo("frontdesk-1")).json()
    assert [(a["kind"], a["priority"]) for a in alerts] == [("feedback", "normal"), ("feedback_possible_harm", "high")]
    fb = client.get("/feedback", headers=demo("frontdesk-1")).json()
    assert [f["harm_keywords_flagged"] for f in fb] == [False, True]
    assert client.get("/feedback", headers=demo("provider-1")).status_code == 403
    # Not part of clinical messaging.
    assert client.get("/messages/threads", headers=demo("patient-1")).json() == []


# ---------------------------------------------------------------- home readings
def test_home_readings_send_only_labeled_and_unreviewed_alert(client):
    _cfg(client, {"features": {"home_readings": True}, "unreviewed_alert_hours": 1})
    now = utcnow()
    r = client.post(
        "/patient/readings",
        headers=demo("patient-1"),
        json={"kind": "heart_rate", "value": 190, "measured_at": now.isoformat()},
    )
    assert r.json()["label"] == "Patient-reported, not reviewed"
    assert "alert" not in r.text.lower()  # no thresholds or alerts on values
    future = {"kind": "heart_rate", "value": 1, "measured_at": (now + timedelta(days=1)).isoformat()}
    assert client.post("/patient/readings", headers=demo("patient-1"), json=future).status_code == 422
    with client.app.state.db.SessionLocal() as s:
        assert run_sweeps(s, client.app.state.cipher, now + timedelta(hours=2))["unreviewed_alerts"] == 1
    rows = client.get("/provider/patients/patient-1/readings", headers=demo("provider-1")).json()
    assert rows[0]["value"] == 190 and rows[0]["unit"] == "bpm" and rows[0]["label"] == "Patient-reported, not reviewed"
    assert (
        client.get("/provider/patients/patient-1/readings", headers=demo("provider-1")).json()[0]["label"]
        == "Patient-reported, reviewed"
    )
    assert client.get("/provider/patients/patient-1/readings", headers=demo("provider-2")).status_code == 404


# ---------------------------------------------------------------- attachments
def test_attachment_metadata_stripping_unit():
    clean = files.strip_png(_png())
    assert b"Jane Patient" not in clean and b"GPS" not in clean and clean.endswith(b"IEND\xaeB`\x82")
    j = files.strip_jpeg(_jpeg())
    assert b"Exif" not in j and b"comment" not in j and b"JFIF" in j and j.endswith(b"\xff\xd9")
    for bad in (b"%PDF-1.7 ...", b"GIF89a"):
        with pytest.raises(files.FileRejected):
            files.sanitize(bad, "application/pdf")
    with pytest.raises(files.FileRejected):
        files.sanitize(_png(), "image/jpeg")
    with pytest.raises(files.FileRejected):
        files.strip_png(files.PNG_SIG + b"\x00\x00")
    with pytest.raises(files.FileRejected):
        files.strip_jpeg(b"\xff\xd8\x00")


def test_attachments_need_scanner_and_are_labeled():
    with build() as c:
        _cfg(c, {"features": {"patient_attachments": True}, "attachment_max_bytes": 2048})
        tid = _thread(c)
        body = {"content_type": "image/png", "data_b64": base64.b64encode(_png()).decode()}
        assert c.post(f"/messages/threads/{tid}/attachments", headers=demo("patient-1"), json=body).status_code == 503
    from fastapi.testclient import TestClient

    from staffmissive.db import Base
    from staffmissive.main import create_app
    from staffmissive.seed import seed_demo

    from .conftest import FetchCounter, jwks_doc

    scanned: list[bytes] = []

    def scanner(data: bytes) -> bool:
        scanned.append(data)
        return b"EICAR" not in data

    app = create_app(make_settings(), jwks_fetcher=FetchCounter(jwks_doc()), malware_scanner=scanner)
    Base.metadata.create_all(app.state.db.engine)
    with app.state.db.SessionLocal() as s:
        seed_demo(s, app.state.settings)
    with TestClient(app) as c:
        _cfg(c, {"features": {"patient_attachments": True}, "attachment_max_bytes": 2048})
        tid = _thread(c)
        r = c.post(
            f"/messages/threads/{tid}/attachments",
            headers=demo("patient-1"),
            json={"content_type": "image/png", "data_b64": base64.b64encode(_png()).decode()},
        )
        assert r.status_code == 200, r.text
        assert r.json()["label"].startswith("Patient-submitted") and r.json()["ai_analysis"] == "never"
        assert b"Jane Patient" not in scanned[0]
        aid = r.json()["id"]
        got = c.get(f"/messages/threads/{tid}/attachments/{aid}", headers=demo("provider-1")).json()
        assert got["label"] == "Patient-submitted. Not reviewed by your care team."
        assert b"Jane Patient" not in base64.b64decode(got["data_b64"])
        again = c.get(f"/messages/threads/{tid}/attachments/{aid}", headers=demo("patient-1")).json()
        assert "Reviewed" in again["label"]
        assert c.get(f"/messages/threads/{tid}/attachments/{aid}", headers=demo("patient-2")).status_code == 404
        big = {"content_type": "image/png", "data_b64": base64.b64encode(_png() + b"\x00" * 4096).decode()}
        assert c.post(f"/messages/threads/{tid}/attachments", headers=demo("patient-1"), json=big).status_code == 413
        pdf = {"content_type": "application/pdf", "data_b64": base64.b64encode(b"%PDF-1.4 x").decode()}
        assert c.post(f"/messages/threads/{tid}/attachments", headers=demo("patient-1"), json=pdf).status_code == 415
        assert (
            c.post(
                f"/messages/threads/{tid}/attachments",
                headers=demo("patient-1"),
                json={"content_type": "image/png", "data_b64": "!!!!"},
            ).status_code
            == 422
        )
        evil = _png().replace(b"IDAT", b"IDAT", 1)[:-12] + b""  # truncated -> rejected as malformed
        r = c.post(
            f"/messages/threads/{tid}/attachments",
            headers=demo("patient-1"),
            json={"content_type": "image/png", "data_b64": base64.b64encode(evil).decode()},
        )
        assert r.status_code == 415
        j = _jpeg().replace(b"\x12\x34", b"EICAR")
        r = c.post(
            f"/messages/threads/{tid}/attachments",
            headers=demo("patient-1"),
            json={"content_type": "image/jpeg", "data_b64": base64.b64encode(j).decode()},
        )
        assert r.status_code == 422 and "malware" in r.json()["detail"]
        assert c.post(f"/messages/threads/{tid}/attachments", headers=demo("provider-1"), json=body).status_code == 403


# ---------------------------------------------------------------- pre-send warnings
def test_presend_warnings_are_advisory(client):
    tid = _thread(client)
    r = client.post(
        f"/messages/threads/{tid}/presend-check", headers=demo("provider-1"), json={"body": "Same plan as patient-2."}
    )
    assert r.json()["blocking"] is False and [w["rule"] for w in r.json()["warnings"]] == ["other_patient_reference"]
    r = client.post(
        f"/messages/threads/{tid}/presend-check", headers=demo("provider-1"), json={"body": "Your HIV test is back"}
    )
    assert [w["rule"] for w in r.json()["warnings"]] == ["unlabeled_sensitive_content"]
    r = client.post(
        f"/messages/threads/{tid}/presend-check",
        headers=demo("provider-1"),
        json={"body": "Your HIV test is back", "sensitive": True},
    )
    assert r.json()["warnings"] == []
    # Send is never blocked; warnings are returned alongside.
    r = client.post(
        f"/messages/threads/{tid}/messages",
        headers=demo("provider-1"),
        json={"body": "Ask patient-2 too; depression screen"},
    )
    assert r.status_code == 200 and len(r.json()["warnings"]) == 2
    assert (
        client.post(f"/messages/threads/{tid}/presend-check", headers=demo("patient-1"), json={"body": "x"}).status_code
        == 403
    )
    assert (
        "warnings"
        not in client.post(f"/messages/threads/{tid}/messages", headers=demo("patient-1"), json={"body": "x"}).json()
    )


# ---------------------------------------------------------------- research export
def test_research_export_safe_harbor_and_opt_out(client):
    _cfg(client, {"features": {"research_export": True}, "privacy_officer_id": "admin-1"})
    for pid, prov, key in (("patient-1", "provider-1", "k-000001"), ("patient-2", "provider-2", "k-000002")):
        aid = client.post(
            "/surveys/wellbeing-demo/assignments", headers=demo(prov), json={"patient_id": pid, "idempotency_key": key}
        ).json()["id"]
        client.post(f"/assignments/{aid}/responses", headers=demo(pid), json={"answers": {"q1": 1, "q2": 1}})
    client.post("/patient/research-opt-out", headers=demo("patient-2"))
    out = client.get("/admin/research-export", headers=demo("admin-1")).json()
    assert len(out["records"]) == 1
    rec = out["records"][0]
    assert set(rec) == {"subject", "instrument", "instrument_version", "score", "year"}
    assert "patient" not in str(out["records"])
    assert client.get("/admin/research-export", headers=demo("provider-1")).status_code == 403
    assert "research.export" in _actions(client) and "research.opt_out.true" in _actions(client)


# ---------------------------------------------------------------- care-plan reminders
def test_care_plan_reminders_generic_and_stopped_on_discharge(client):
    _cfg(client, {"features": {"care_plan_reminders": True}})
    r = client.post(
        "/provider/patients/patient-1/care-plan-reminders", headers=demo("provider-1"), json={"template": "check_app"}
    )
    assert r.status_code == 200 and "patient" not in r.json()["text"].lower()
    assert (
        client.post(
            "/provider/patients/patient-2/care-plan-reminders",
            headers=demo("provider-1"),
            json={"template": "check_app"},
        ).status_code
        == 404
    )
    client.post("/admin/patients/patient-1/care-status", headers=demo("admin-1"), json={"status": "discharged"})
    assert (
        client.post(
            "/provider/patients/patient-1/care-plan-reminders",
            headers=demo("provider-1"),
            json={"template": "check_app"},
        ).status_code
        == 409
    )


# ---------------------------------------------------------------- assigned content: observed reading only
def test_content_reading_behavior_observed_only(client):
    from staffmissive.models import ContentPin

    with client.app.state.db.SessionLocal() as s:
        s.add(
            ContentPin(
                organization_id="clinic-1",
                slug="sleep-tips",
                revision=3,
                title="t",
                body="b",
                body_sha256="0" * 64,
                pinned_by="admin-1",
                approved_by="provider-1",
                approved_at=utcnow(),
            )
        )
        s.commit()
    r = client.post(
        "/provider/patients/patient-1/content-assignments", headers=demo("provider-1"), json={"slug": "sleep-tips"}
    )
    assert r.json()["revision"] == 3
    again = client.post(
        "/provider/patients/patient-1/content-assignments", headers=demo("provider-1"), json={"slug": "sleep-tips"}
    )
    assert again.json()["id"] == r.json()["id"]
    assert (
        client.post(
            "/provider/patients/patient-1/content-assignments", headers=demo("provider-1"), json={"slug": "nope"}
        ).status_code
        == 404
    )
    view = client.get("/provider/patients/patient-1/content-assignments", headers=demo("provider-1")).json()
    assert view["items"][0]["status"] == "not opened" and "Does not indicate understanding" in view["label"]
    cid = client.get("/patient/content-assignments", headers=demo("patient-1")).json()[0]["id"]
    client.post(f"/patient/content-assignments/{cid}/reading", headers=demo("patient-1"), json={"event": "open"})
    client.post(
        f"/patient/content-assignments/{cid}/reading",
        headers=demo("patient-1"),
        json={"event": "progress", "scroll_pct": 80, "seconds": 45},
    )
    client.post(
        f"/patient/content-assignments/{cid}/reading",
        headers=demo("patient-1"),
        json={"event": "progress", "scroll_pct": 40, "seconds": 5},
    )
    item = client.get("/provider/patients/patient-1/content-assignments", headers=demo("provider-1")).json()["items"][0]
    assert (item["status"], item["open_count"], item["max_scroll_pct"], item["seconds_open"]) == ("opened", 1, 80, 50)
    assert not any(k for k in item if "understand" in k or "comprehension" in k)
    assert (
        client.post(
            f"/patient/content-assignments/{cid}/reading", headers=demo("patient-2"), json={"event": "open"}
        ).status_code
        == 404
    )
