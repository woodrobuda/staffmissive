"""Object-level authorization / IDOR: cross-org and cross-patient attempts."""

from __future__ import annotations

from .conftest import assign, demo


def _thread(c, provider="provider-1", patient="patient-1"):
    r = c.post(
        "/messages/threads",
        headers=demo(provider),
        json={"patient_id": patient, "subject": "Check-in", "body": "Hello"},
    )
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_provider_cannot_assign_unrelated_patient_same_org(client):
    assert assign(client, patient="patient-2").status_code == 404


def test_provider_cannot_assign_cross_org_patient(client):
    assert assign(client, patient="patient-9").status_code == 404


def test_provider_cannot_assign_to_non_patient(client):
    assert assign(client, patient="provider-2").status_code == 404


def test_patient_cannot_submit_other_patients_assignment(client):
    aid = assign(client).json()["id"]
    for who in ("patient-2", "patient-9"):
        r = client.post(f"/assignments/{aid}/responses", headers=demo(who), json={"answers": {"q1": 1, "q2": 1}})
        assert r.status_code == 404
        assert client.get(f"/patient/assignments/{aid}", headers=demo(who)).status_code == 404


def test_other_provider_cannot_read_result(client):
    aid = assign(client).json()["id"]
    client.post(f"/assignments/{aid}/responses", headers=demo("patient-1"), json={"answers": {"q1": 1, "q2": 1}})
    for who in ("provider-2", "provider-9"):
        assert client.get(f"/provider/assignments/{aid}/result", headers=demo(who)).status_code == 404
        assert client.post(f"/provider/assignments/{aid}/cancel", headers=demo(who)).status_code == 404


def test_role_enforcement(client):
    aid = assign(client).json()["id"]
    assert client.get(f"/provider/assignments/{aid}/result", headers=demo("patient-1")).status_code == 403
    assert (
        client.post(
            f"/assignments/{aid}/responses", headers=demo("provider-1"), json={"answers": {"q1": 1, "q2": 1}}
        ).status_code
        == 403
    )
    assert client.get("/messages/threads", headers=demo("admin-1")).status_code == 403
    assert client.get("/admin/audit/verify", headers=demo("provider-1")).status_code == 403


def test_thread_participants_only(client):
    tid = _thread(client)
    for who in ("provider-2", "patient-2", "provider-9", "patient-9", "admin-1"):
        assert client.get(f"/messages/threads/{tid}/messages", headers=demo(who)).status_code == 404
        assert (
            client.post(f"/messages/threads/{tid}/messages", headers=demo(who), json={"body": "intrude"}).status_code
            == 404
        )
    assert client.get("/messages/threads", headers=demo("patient-2")).json() == []


def test_cannot_open_thread_with_unrelated_or_cross_org_patient(client):
    for patient in ("patient-2", "patient-9", "provider-2"):
        r = client.post(
            "/messages/threads", headers=demo("provider-1"), json={"patient_id": patient, "subject": "x", "body": "y"}
        )
        assert r.status_code == 404


def test_ended_relationship_revokes_access(client):
    tid = _thread(client)
    aid = assign(client).json()["id"]
    rels = client.app.state.db.SessionLocal()
    from staffmissive.models import CareRelationship

    rel = rels.query(CareRelationship).filter_by(provider_id="provider-1", patient_id="patient-1").one()
    rels.close()
    assert client.post(f"/admin/care-relationships/{rel.id}/end", headers=demo("admin-1")).status_code == 200
    assert (
        client.post(f"/messages/threads/{tid}/messages", headers=demo("provider-1"), json={"body": "x"}).status_code
        == 404
    )
    assert (
        client.post(f"/messages/threads/{tid}/messages", headers=demo("patient-1"), json={"body": "x"}).status_code
        == 404
    )
    assert client.get("/messages/threads", headers=demo("provider-1")).json() == []
    assert (
        client.post(
            f"/assignments/{aid}/responses", headers=demo("patient-1"), json={"answers": {"q1": 1, "q2": 1}}
        ).status_code
        == 404
    )
    assert client.get(f"/provider/assignments/{aid}/result", headers=demo("provider-1")).status_code == 404
    assert client.get("/provider/patients", headers=demo("provider-1")).json() == []


def test_admin_scoped_to_org(client):
    from staffmissive.models import CareRelationship

    with client.app.state.db.SessionLocal() as s:
        rel9 = s.query(CareRelationship).filter_by(provider_id="provider-9").one().id
    assert client.post(f"/admin/care-relationships/{rel9}/end", headers=demo("admin-1")).status_code == 404
    r = client.post(
        "/admin/care-relationships",
        headers=demo("admin-1"),
        json={"provider_id": "provider-1", "patient_id": "patient-9"},
    )
    assert r.status_code == 404


def test_admin_creates_relationship_then_access_granted(client):
    assert assign(client, patient="patient-2").status_code == 404
    r = client.post(
        "/admin/care-relationships",
        headers=demo("admin-1"),
        json={"provider_id": "provider-1", "patient_id": "patient-2"},
    )
    assert r.status_code == 200
    assert (
        client.post(
            "/admin/care-relationships",
            headers=demo("admin-1"),
            json={"provider_id": "provider-1", "patient_id": "patient-2"},
        ).status_code
        == 409
    )
    assert assign(client, patient="patient-2").status_code == 200


def test_denials_are_audited(client):
    assign(client, patient="patient-9")
    from staffmissive.models import AuditEvent

    with client.app.state.db.SessionLocal() as s:
        ev = s.query(AuditEvent).filter_by(outcome="denied").all()
    assert ev and ev[0].action == "assignment.create"


def test_path_param_validation(client):
    assert client.get("/patient/assignments/0", headers=demo("patient-1")).status_code == 422
    assert client.get("/patient/assignments/99999999999", headers=demo("patient-1")).status_code == 422
    assert (
        client.post(
            "/surveys/bad%20id/assignments",
            headers=demo("provider-1"),
            json={"patient_id": "patient-1", "idempotency_key": "abcdefgh"},
        ).status_code
        == 422
    )
