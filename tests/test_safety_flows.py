"""Crisis notice, PHQ-9/GAD-7 handling, incomplete surveys, discharge/death, clinician departure."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from staffmissive.db import utcnow
from staffmissive.jobs import run_sweeps
from staffmissive.models import AuditEvent, CareAlert, Reminder

from .conftest import assign, demo


def _assign(c, instrument="phq-9", patient="patient-1", provider="provider-1", key="k-000001", due=None):
    body = {"patient_id": patient, "idempotency_key": key}
    if due is not None:
        body["due_at"] = due.isoformat()
    r = c.post(f"/surveys/{instrument}/assignments", headers=demo(provider), json=body)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _phq(item9=0, base=1):
    a = {f"q{i}": base for i in range(1, 9)}
    a["q9"] = item9
    return a


def _thread(c, who="provider-1", patient="patient-1"):
    return c.post("/messages/threads", headers=demo(who), json={"patient_id": patient, "subject": "s", "body": "b"})


def _actions(c):
    with c.app.state.db.SessionLocal() as s:
        return [e.action for e in s.scalars(select(AuditEvent).order_by(AuditEvent.id)).all()]


def _sweep(c, now=None):
    with c.app.state.db.SessionLocal() as s:
        return run_sweeps(s, c.app.state.cipher, now)


# ---------------------------------------------------------------- emergency notice (locked)
def test_emergency_notice_on_patient_surfaces(client):
    t = _thread(client)
    assert "988" in t.json()["emergency_notice"]
    tid = t.json()["id"]
    for path in ("/messages/threads", f"/messages/threads/{tid}/messages", "/patient/assignments"):
        r = client.get(path, headers=demo("patient-1"))
        assert "911" in r.headers["X-Emergency-Notice"] and "988" in r.headers["X-Emergency-Notice"]
    r = client.post(f"/messages/threads/{tid}/messages", headers=demo("patient-1"), json={"body": "hi"})
    assert "988" in r.json()["emergency_notice"]


def test_emergency_notice_cannot_be_turned_off_by_config(client):
    r = client.post(
        "/admin/org-config",
        headers=demo("admin-1"),
        json={
            "settings": {"emergency_banner": False},
            "accepted_by_name": "A B",
            "accepted_by_title": "CMO",
            "attestation": True,
        },
    )
    assert r.status_code == 422
    assert "988" in client.get("/messages/threads", headers=demo("patient-1")).headers["X-Emergency-Notice"]


# ---------------------------------------------------------------- PHQ-9 item 9
def test_phq9_item9_positive_shows_crisis_and_alerts_clinician(client):
    aid = _assign(client)
    r = client.post(f"/assignments/{aid}/responses", headers=demo("patient-1"), json={"answers": _phq(item9=1)})
    assert r.status_code == 200
    body = r.json()
    assert body["crisis"]["show"] is True and "988" in body["crisis"]["message"]
    assert "score" not in body  # patients are not given an interpretation of validated scores
    alerts = client.get("/staff/alerts", headers=demo("provider-1")).json()
    assert [a["kind"] for a in alerts] == ["self_harm_item"] and alerts[0]["priority"] == "urgent"
    assert "alert.self_harm_item" in _actions(client)


def test_phq9_item9_zero_no_crisis(client):
    aid = _assign(client)
    r = client.post(f"/assignments/{aid}/responses", headers=demo("patient-1"), json={"answers": _phq(item9=0)})
    assert "crisis" not in r.json()
    assert client.get("/staff/alerts", headers=demo("provider-1")).json() == []


def test_item9_on_partial_save_routes_to_org_safety_contact(client):
    client.post(
        "/admin/org-config",
        headers=demo("admin-1"),
        json={
            "settings": {"safety_contact_id": "nurse-1"},
            "accepted_by_name": "A B",
            "accepted_by_title": "CMO",
            "attestation": True,
        },
    )
    aid = _assign(client)
    r = client.post(
        f"/assignments/{aid}/progress", headers=demo("patient-1"), json={"answers": {"q9": 2}, "last_item": "q9"}
    )
    assert r.status_code == 200 and r.json()["crisis"]["show"] is True
    assert [a["kind"] for a in client.get("/staff/alerts", headers=demo("nurse-1")).json()] == ["self_harm_item"]
    # Saving again does not duplicate the alert.
    client.post(f"/assignments/{aid}/progress", headers=demo("patient-1"), json={"answers": {"q1": 0}})
    assert len(client.get("/staff/alerts", headers=demo("nurse-1")).json()) == 1


def test_partial_progress_validation_and_merge(client):
    aid = _assign(client)
    assert (
        client.post(f"/assignments/{aid}/progress", headers=demo("patient-1"), json={"answers": {"zz": 1}}).status_code
        == 422
    )
    assert (
        client.post(f"/assignments/{aid}/progress", headers=demo("patient-1"), json={"answers": {"q1": 9}}).status_code
        == 422
    )
    client.post(f"/assignments/{aid}/progress", headers=demo("patient-1"), json={"answers": {"q1": 1}})
    r = client.post(
        f"/assignments/{aid}/progress", headers=demo("patient-1"), json={"answers": {"q2": 1}, "last_item": "q2"}
    )
    assert r.json() == {"assignment_id": aid, "answered": 2, "total": 9}
    assert (
        client.post(f"/assignments/{aid}/progress", headers=demo("patient-2"), json={"answers": {"q2": 1}}).status_code
        == 404
    )


def test_validated_instrument_structure_enforced(client):
    bad = {"title": "x", "scoring": "phq9", "questions": {"q1": {"min": 0, "max": 3}}}
    assert client.post("/admin/instruments/my-phq/versions", headers=demo("admin-1"), json=bad).status_code == 422
    good = {"title": "GAD", "scoring": "gad7", "questions": {f"q{i}": {"min": 0, "max": 3} for i in range(1, 8)}}
    assert client.post("/admin/instruments/my-gad/versions", headers=demo("admin-1"), json=good).status_code == 200
    good["scoring"] = None
    assert client.post("/admin/instruments/my-gad/versions", headers=demo("admin-1"), json=good).status_code == 409


# ---------------------------------------------------------------- results review + trends
def test_result_review_label_and_trend(client):
    a1 = _assign(client, key="k-000001")
    client.post(f"/assignments/{a1}/responses", headers=demo("patient-1"), json={"answers": _phq(base=2)})
    a2 = _assign(client, key="k-000002")
    client.post(f"/assignments/{a2}/responses", headers=demo("patient-1"), json={"answers": _phq(base=0)})
    r1 = client.get(f"/provider/assignments/{a1}/result", headers=demo("provider-1")).json()
    assert r1["review_status"] == "patient-reported, not reviewed"
    assert (
        client.get(f"/provider/assignments/{a1}/result", headers=demo("provider-1")).json()["review_status"]
        == "reviewed"
    )
    tr = client.get("/provider/patients/patient-1/trends/phq-9", headers=demo("provider-1")).json()
    assert tr["instrument"] == "PHQ-9" and "Not a diagnosis" in tr["label"] and tr["minimal_important_difference"] == 5
    assert [p["score"] for p in tr["points"]] == [16, 0]
    assert tr["points"][0]["band"] == "moderately severe" and tr["points"][1]["band"] == "minimal"
    assert tr["points"][1]["change_from_previous"] == -16 and tr["points"][1]["meets_mid"] is True
    assert tr["points"][1]["review_status"] == "patient-reported, not reviewed"
    assert client.get("/provider/patients/patient-2/trends/phq-9", headers=demo("provider-1")).status_code == 404
    assert (
        client.get("/provider/patients/patient-1/trends/wellbeing-demo", headers=demo("provider-1")).status_code == 404
    )
    assert "trend.read" in _actions(client)


# ---------------------------------------------------------------- sweeps
def test_one_reminder_then_neutral_incomplete_then_stronger_flag(client):
    now = utcnow()
    a1 = _assign(client, key="k-000001", due=now + timedelta(hours=2))
    client.post(
        f"/assignments/{a1}/progress",
        headers=demo("patient-1"),
        json={"answers": {"q1": 1, "q2": 0}, "last_item": "q2"},
    )
    assert _sweep(client)["reminders"] == 1
    assert _sweep(client)["reminders"] == 0  # only one reminder
    out = _sweep(client, now + timedelta(hours=3))
    assert out["incomplete_flags"] == 1
    alerts = client.get("/staff/alerts", headers=demo("provider-1")).json()
    assert alerts[0]["kind"] == "survey_incomplete" and alerts[0]["priority"] == "normal"
    assert alerts[0]["detail"] == {
        "note": "Started, not completed",
        "answered_items": ["q1", "q2"],
        "stop_point": "q2",
        "consecutive_incomplete": 1,
    }
    a2 = _assign(client, key="k-000002", due=now + timedelta(hours=4))
    assert a2
    _sweep(client, now + timedelta(hours=5))
    kinds = [(a["kind"], a["priority"]) for a in client.get("/staff/alerts", headers=demo("provider-1")).json()]
    assert ("survey_incomplete_outreach", "high") in kinds
    with client.app.state.db.SessionLocal() as s:
        assert all("check-in" not in r.kind for r in s.scalars(select(Reminder)).all())


def test_unreviewed_patient_data_alert(client):
    aid = assign(client).json()["id"]
    client.post(f"/assignments/{aid}/responses", headers=demo("patient-1"), json={"answers": {"q1": 1, "q2": 1}})
    assert _sweep(client)["unreviewed_alerts"] == 0
    assert _sweep(client, utcnow() + timedelta(hours=73))["unreviewed_alerts"] == 1
    alerts = client.get("/staff/alerts", headers=demo("provider-1")).json()
    assert alerts[-1]["kind"] == "unreviewed_patient_data"
    r = client.post(f"/staff/alerts/{alerts[-1]['id']}/acknowledge", headers=demo("provider-1"))
    assert r.status_code == 200 and r.json()["acknowledged_at"]
    assert client.get("/staff/alerts", headers=demo("provider-1")).json() == []
    assert len(client.get("/staff/alerts?include_acknowledged=true", headers=demo("provider-1")).json()) == 1
    assert client.post(f"/staff/alerts/{alerts[-1]['id']}/acknowledge", headers=demo("provider-2")).status_code == 404
    assert client.get("/staff/alerts", headers=demo("patient-1")).status_code == 403


# ---------------------------------------------------------------- discharge / death
def test_discharge_stops_prompts_and_blocks_outbound_but_keeps_records(client):
    tid = _thread(client).json()["id"]
    aid = _assign(client, due=utcnow() + timedelta(hours=2))
    r = client.post("/admin/patients/patient-1/care-status", headers=demo("admin-1"), json={"status": "discharged"})
    assert r.status_code == 200 and r.json()["stopped_items"] == 1
    assert client.get("/patient/assignments", headers=demo("patient-1")).json()[0]["status"] == "cancelled"
    assert _sweep(client)["reminders"] == 0
    r = client.post(f"/messages/threads/{tid}/messages", headers=demo("provider-1"), json={"body": "x"})
    assert r.status_code == 409 and "blocked" in r.json()["detail"]
    assert _thread(client).status_code == 409
    r = client.post(
        "/surveys/phq-9/assignments",
        headers=demo("provider-1"),
        json={"patient_id": "patient-1", "idempotency_key": "k-000010"},
    )
    assert r.status_code == 409
    assert client.get(f"/messages/threads/{tid}/messages", headers=demo("provider-1")).status_code == 200  # kept
    assert "message.outbound_blocked" in _actions(client)
    assert aid
    # Re-admission re-enables messaging.
    client.post("/admin/patients/patient-1/care-status", headers=demo("admin-1"), json={"status": "active"})
    assert (
        client.post(f"/messages/threads/{tid}/messages", headers=demo("provider-1"), json={"body": "x"}).status_code
        == 200
    )


def test_deceased_is_final(client):
    assert (
        client.post(
            "/admin/patients/patient-1/care-status", headers=demo("admin-1"), json={"status": "deceased"}
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/admin/patients/patient-1/care-status", headers=demo("admin-1"), json={"status": "active"}
        ).status_code
        == 409
    )
    assert (
        client.post(
            "/admin/patients/patient-1/care-status", headers=demo("admin-1"), json={"status": "deceased"}
        ).status_code
        == 409
    )
    assert (
        client.post(
            "/admin/patients/patient-9/care-status", headers=demo("admin-1"), json={"status": "deceased"}
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/admin/patients/patient-1/care-status", headers=demo("provider-1"), json={"status": "active"}
        ).status_code
        == 403
    )


# ---------------------------------------------------------------- clinician departure (locked)
def test_departing_clinician_requires_named_successor(client):
    r = client.post("/admin/staff/provider-1/deprovision", headers=demo("admin-1"), json={})
    assert r.status_code == 422
    for bad in ("provider-1", "frontdesk-1", "patient-1", "provider-9", "nobody"):
        r = client.post("/admin/staff/provider-1/deprovision", headers=demo("admin-1"), json={"successor_id": bad})
        assert r.status_code == 422, bad
    # Still active: access not removed.
    assert client.get("/provider/patients", headers=demo("provider-1")).status_code == 200


def test_departure_reassigns_open_work_and_notifies_patients(client):
    tid = _thread(client).json()["id"]
    open_a = _assign(client, key="k-000001")
    done_a = _assign(client, key="k-000002")
    client.post(f"/assignments/{done_a}/responses", headers=demo("patient-1"), json={"answers": _phq(item9=1)})
    r = client.post("/admin/staff/provider-1/deprovision", headers=demo("admin-1"), json={"successor_id": "provider-2"})
    assert r.status_code == 200, r.text
    assert r.json()["reassigned"] == {
        "threads": 1,
        "assignments": 2,
        "unreviewed_results": 1,
        "relationships": 1,
        "alerts": 1,
        "patients": 1,
    }
    # Departing clinician has no access; successor has it all.
    assert client.get("/provider/patients", headers=demo("provider-1")).status_code == 401
    assert client.get(f"/messages/threads/{tid}/messages", headers=demo("provider-2")).status_code == 200
    assert client.get(f"/provider/assignments/{done_a}/result", headers=demo("provider-2")).status_code == 200
    assert client.post(f"/provider/assignments/{open_a}/cancel", headers=demo("provider-2")).status_code == 200
    assert [a["kind"] for a in client.get("/staff/alerts", headers=demo("provider-2")).json()] == ["self_harm_item"]
    notices = client.get("/patient/notices", headers=demo("patient-1")).json()
    assert notices[0]["kind"] == "care_team_change" and "provider-1" not in notices[0]["text"]
    assert {"care.reassign", "staff.deprovision"} <= set(_actions(client))
    with client.app.state.db.SessionLocal() as s:
        assert s.scalars(select(CareAlert)).first() is not None


def test_non_clinical_staff_deprovision_without_successor(client):
    r = client.post("/admin/staff/frontdesk-1/deprovision", headers=demo("admin-1"), json={})
    assert r.status_code == 200
    assert client.post("/admin/staff/admin-1/deprovision", headers=demo("admin-1"), json={}).status_code == 409
    assert client.post("/admin/staff/patient-1/deprovision", headers=demo("admin-1"), json={}).status_code == 404
