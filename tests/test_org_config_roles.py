"""Org configuration (strict defaults, locked minimums), staff roles, audit of PHI reads."""

from __future__ import annotations

from sqlalchemy import select

from staffmissive.models import AuditEvent

from .conftest import assign, bearer, demo


def _accept(c, settings, who="admin-1", **extra):
    body = {
        "settings": settings,
        "accepted_by_name": "Dana Officer",
        "accepted_by_title": "Chief Medical Officer",
        "attestation": True,
        **extra,
    }
    return c.post("/admin/org-config", headers=demo(who), json=body)


def _actions(c):
    with c.app.state.db.SessionLocal() as s:
        return [e.action for e in s.scalars(select(AuditEvent).order_by(AuditEvent.id)).all()]


def test_defaults_are_strict_and_all_features_off(client):
    r = client.get("/admin/org-config", headers=demo("admin-1"))
    assert r.status_code == 200
    body = r.json()
    assert body["configured"] is False and body["version"] == 0
    assert not any(body["settings"]["features"].values())
    assert body["settings"]["appointments_mode"] == "none"
    assert body["settings"]["teen_proxy_visibility"] == "strict"
    assert body["settings"]["record_retention_years"] == 6
    assert set(body["locked_minimums"]) == {
        "crisis_handoff",
        "ai_self_identification",
        "clinician_approval_before_publishing",
        "audit_logging",
        "no_ai_drafted_dosing",
        "clinician_departure_reassignment",
        "clinician_confirms_condition",
        "no_automatic_disclosure",
        "engagement_not_understanding",
    }


def test_accept_config_is_versioned_and_audited(client):
    r = _accept(client, {"features": {"feedback_channel": True}, "patient_experience_contact_id": "nurse-1"})
    assert r.status_code == 200, r.text
    assert r.json()["version"] == 1 and r.json()["accepted_by_name"] == "Dana Officer"
    r2 = _accept(client, {}, expected_version=1)
    assert r2.json()["version"] == 2
    assert _accept(client, {}, expected_version=1).status_code == 409
    hist = client.get("/admin/org-config/history", headers=demo("admin-1")).json()
    assert [h["version"] for h in hist] == [1, 2, 3][:2]
    assert _actions(client).count("org_config.accept") == 2
    # Other orgs are unaffected.
    assert client.get("/admin/org-config", headers=demo("admin-9")).json()["configured"] is False


def test_locked_minimums_cannot_be_configured(client):
    for bad in (
        {"crisis_handoff": False},
        {"audit_logging": False},
        {"no_ai_drafted_dosing": False},
        {"clinician_departure_reassignment": False},
        {"features": {"crisis_banner": False}},
        {"features": {"ai_self_identification": False}},
        {"clinician_approval_before_publishing": False},
    ):
        assert _accept(client, bad).status_code == 422, bad
    assert _accept(client, {"record_retention_years": 2}).status_code == 422  # below floor


def test_config_requires_attestation_and_consistency(client):
    assert _accept(client, {}, attestation=False).status_code == 422
    assert _accept(client, {"features": {"break_glass": True}}).status_code == 422  # needs privacy officer
    assert _accept(client, {"appointments_mode": "scheduling_link"}).status_code == 422
    assert _accept(client, {"features": {"video_visits": True}}).status_code == 422
    assert _accept(client, {"scheduling_url": "http://insecure.example"}).status_code == 422
    assert _accept(client, {"safety_contact_id": "patient-1"}).status_code == 422
    assert _accept(client, {"safety_contact_id": "provider-9"}).status_code == 422  # other org


def test_config_endpoints_admin_only(client):
    for who in ("provider-1", "nurse-1", "frontdesk-1", "patient-1"):
        assert client.get("/admin/org-config", headers=demo(who)).status_code == 403
        assert _accept(client, {}, who=who).status_code == 403


def test_safety_minimums_visible_to_everyone(client):
    r = client.get("/safety/minimums", headers=demo("patient-1"))
    assert "988" in r.json()["emergency_notice"] and "911" in r.json()["emergency_notice"]


def test_previously_unaudited_reads_are_audited(client):
    aid = assign(client).json()["id"]
    client.post(
        "/messages/threads", headers=demo("provider-1"), json={"patient_id": "patient-1", "subject": "s", "body": "b"}
    )
    client.get("/provider/patients", headers=demo("provider-1"))
    client.get("/messages/threads", headers=demo("provider-1"))
    client.get("/messages/threads", headers=demo("patient-1"))
    client.get(f"/patient/assignments/{aid}", headers=demo("patient-1"))
    acts = _actions(client)
    assert "patients.list" in acts
    assert acts.count("threads.list") == 2
    assert "assignment.read" in acts
    with client.app.state.db.SessionLocal() as s:
        ev = s.scalars(select(AuditEvent).where(AuditEvent.action == "assignment.read")).one()
        assert ev.resource_id == str(aid) and ev.actor_id == "patient-1"


def test_front_desk_and_admin_cannot_see_patient_content(client):
    aid = assign(client).json()["id"]
    for who in ("frontdesk-1", "admin-1"):
        assert client.get("/provider/patients", headers=demo(who)).status_code == 403
        assert client.get("/messages/threads", headers=demo(who)).status_code == 403
        assert client.get(f"/provider/assignments/{aid}/result", headers=demo(who)).status_code == 403
        r = client.post(
            "/messages/threads", headers=demo(who), json={"patient_id": "patient-1", "subject": "s", "body": "b"}
        )
        assert r.status_code == 403


def test_nurse_care_coordinator_with_relationship(client):
    r = client.post(
        "/admin/care-relationships", headers=demo("admin-1"), json={"provider_id": "nurse-1", "patient_id": "patient-1"}
    )
    assert r.status_code == 200
    assert client.get("/provider/patients", headers=demo("nurse-1")).json() == [
        {"id": "patient-1", "organization_id": "clinic-1"}
    ]
    t = client.post(
        "/messages/threads", headers=demo("nurse-1"), json={"patient_id": "patient-1", "subject": "s", "body": "b"}
    )
    assert t.status_code == 200
    tid = t.json()["id"]
    assert client.get(f"/messages/threads/{tid}/messages", headers=demo("nurse-1")).status_code == 200
    # Nurses do not assign instruments (clinician capability).
    assert assign(client, provider="nurse-1").status_code == 403
    # Front desk cannot be put on a care relationship.
    r = client.post(
        "/admin/care-relationships",
        headers=demo("admin-1"),
        json={"provider_id": "frontdesk-1", "patient_id": "patient-1"},
    )
    assert r.status_code == 404


def test_org_can_restrict_but_not_extend_roles(client):
    assert _accept(client, {"role_restrictions": {"nurse": ["messages.send"]}}).status_code == 200
    client.post(
        "/admin/care-relationships", headers=demo("admin-1"), json={"provider_id": "nurse-1", "patient_id": "patient-1"}
    )
    tid = client.post(
        "/messages/threads", headers=demo("provider-1"), json={"patient_id": "patient-1", "subject": "s", "body": "b"}
    ).json()["id"]
    # nurse is not this thread's participant; restricted send also blocks on own threads
    t2 = client.post(
        "/messages/threads", headers=demo("nurse-1"), json={"patient_id": "patient-1", "subject": "s", "body": "b"}
    )
    assert t2.status_code == 200
    r = client.post(f"/messages/threads/{t2.json()['id']}/messages", headers=demo("nurse-1"), json={"body": "x"})
    assert r.status_code == 403
    assert tid
    # Unknown roles in restrictions are rejected (cannot grant patient roles anything).
    assert _accept(client, {"role_restrictions": {"patient": ["x"]}}).status_code == 422


def test_delegated_actor_tokens_cannot_send(client):
    h = bearer("sub-provider-1", extra={"act": {"sub": "ai-gateway"}})
    r = client.post("/messages/threads", headers=h, json={"patient_id": "patient-1", "subject": "s", "body": "b"})
    assert r.status_code == 403
    tid = client.post(
        "/messages/threads", headers=demo("provider-1"), json={"patient_id": "patient-1", "subject": "s", "body": "b"}
    ).json()["id"]
    assert client.post(f"/messages/threads/{tid}/messages", headers=h, json={"body": "x"}).status_code == 403
    # Delegated tokens may still read where the human could.
    assert client.get("/messages/threads", headers=h).status_code == 200
