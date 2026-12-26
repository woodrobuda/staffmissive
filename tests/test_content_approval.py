"""Clinician approval of pinned content versions and guidopress safety recalls."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select

from staffmissive.db import utcnow
from staffmissive.jobs import run_sweeps
from staffmissive.models import AuditEvent, ContentPin

from .conftest import build, demo

STATE: dict = {"rev": 1, "recalls": []}


def handler(req: httpx.Request) -> httpx.Response:
    if req.url.path == "/api/public/recalls":
        since = req.url.params.get("since")
        items = [r for r in STATE["recalls"] if since is None or "recalled_at" not in r or r["recalled_at"] > since]
        return httpx.Response(200, json=items)
    if req.url.path == "/api/public/content/sleep-tips":
        rev = STATE["rev"]
        return httpx.Response(
            200, json={"slug": "sleep-tips", "title": f"Sleep v{rev}", "revision": rev, "body": f"Body {rev}"}
        )
    return httpx.Response(404, json={})


def _propose(c, rev):
    STATE["rev"] = rev
    r = c.post("/admin/content-pins", headers=demo("admin-1"), json={"slug": "sleep-tips", "revision": rev})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "pending_clinician_approval"
    return r.json()["proposal_id"]


def _actions(c):
    with c.app.state.db.SessionLocal() as s:
        return [e.action for e in s.scalars(select(AuditEvent).order_by(AuditEvent.id)).all()]


def test_update_requires_clinician_approval_patients_keep_prior_version():
    STATE.update(rev=1, recalls=[])
    with build(transport=httpx.MockTransport(handler)) as c:
        p1 = _propose(c, 1)
        assert c.get("/content/sleep-tips", headers=demo("patient-1")).status_code == 404
        for who in ("admin-1", "frontdesk-1", "patient-1", "nurse-1"):
            assert c.post(f"/content-pins/proposals/{p1}/approve", headers=demo(who)).status_code == 403
        assert c.post(f"/content-pins/proposals/{p1}/approve", headers=demo("provider-9")).status_code == 404
        assert c.post(f"/content-pins/proposals/{p1}/approve", headers=demo("provider-1")).status_code == 200
        assert c.post(f"/content-pins/proposals/{p1}/approve", headers=demo("provider-1")).status_code == 409
        assert c.get("/content/sleep-tips", headers=demo("patient-1")).json()["revision"] == 1
        p2 = _propose(c, 2)
        props = c.get("/content-pins/proposals", headers=demo("provider-2")).json()
        assert [(x["id"], x["revision"], x["current_revision"]) for x in props] == [(p2, 2, 1)]
        assert c.get("/content-pins/proposals", headers=demo("patient-1")).status_code == 403
        # Until approved, patients keep revision 1.
        assert c.get("/content/sleep-tips", headers=demo("patient-1")).json()["body"] == "Body 1"
        assert c.post(f"/content-pins/proposals/{p2}/reject", headers=demo("provider-2")).status_code == 200
        assert c.get("/content/sleep-tips", headers=demo("patient-1")).json()["body"] == "Body 1"
        p3 = _propose(c, 3)
        c.post(f"/content-pins/proposals/{p3}/approve", headers=demo("provider-2"))
        assert c.get("/content/sleep-tips", headers=demo("patient-1")).json()["body"] == "Body 3"
        acts = _actions(c)
        assert acts.count("content.pin.propose") == 3 and acts.count("content.pin.approve.provider") == 2
        assert "content.pin.reject.provider" in acts


def test_safety_recall_hides_immediately_and_alerts_care_team():
    STATE.update(rev=1, recalls=[])
    with build(transport=httpx.MockTransport(handler)) as c:
        c.post(f"/content-pins/proposals/{_propose(c, 1)}/approve", headers=demo("provider-1"))
        c.post(
            "/provider/patients/patient-1/content-assignments", headers=demo("provider-1"), json={"slug": "sleep-tips"}
        )
        pending = _propose(c, 1)
        assert c.post("/admin/content-recalls/sync", headers=demo("admin-1")).json()["recalls"] == 0
        now = datetime.now(UTC).isoformat()
        STATE["recalls"] = [{"slug": "sleep-tips", "revision": 1, "reason": "x", "recalled_at": now}]
        res = c.post("/admin/content-recalls/sync", headers=demo("admin-1")).json()
        assert res == {"recalls": 1, "pins_hidden": 1, "proposals_closed": 1, "alerts": 1}
        assert c.get("/content/sleep-tips", headers=demo("patient-1")).status_code == 404
        alerts = c.get("/staff/alerts", headers=demo("provider-1")).json()
        assert [(a["kind"], a["priority"]) for a in alerts] == [("content_recalled", "high")]
        assert c.post(f"/content-pins/proposals/{pending}/approve", headers=demo("provider-1")).status_code == 409
        # Cursor advances: re-sync does nothing new.
        assert c.post("/admin/content-recalls/sync", headers=demo("admin-1")).json()["recalls"] == 0
        assert c.post("/admin/content-recalls/sync", headers=demo("provider-1")).status_code == 403
        # Recalled content cannot be newly assigned.
        r = c.post(
            "/provider/patients/patient-1/content-assignments", headers=demo("provider-1"), json={"slug": "sleep-tips"}
        )
        assert r.status_code == 404
        # A corrected revision can be approved again.
        c.post(f"/content-pins/proposals/{_propose(c, 2)}/approve", headers=demo("provider-1"))
        assert c.get("/content/sleep-tips", headers=demo("patient-1")).json()["revision"] == 2


def test_recall_without_assignments_alerts_clinicians_and_feed_errors():
    STATE.update(rev=1, recalls=[])
    with build(transport=httpx.MockTransport(handler)) as c:
        c.post(f"/content-pins/proposals/{_propose(c, 1)}/approve", headers=demo("provider-1"))
        STATE["recalls"] = [
            {"slug": "sleep-tips", "revision": 1, "reason": "x", "recalled_at": datetime.now(UTC).isoformat()}
        ]
        assert (
            c.post("/admin/content-recalls/sync", headers=demo("admin-1")).json()["alerts"] == 2
        )  # provider-1, provider-2
        STATE["recalls"] = [{"bad": 1}]
        assert c.post("/admin/content-recalls/sync", headers=demo("admin-1")).status_code == 502

    def down(req: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    with build(transport=httpx.MockTransport(down)) as c:
        assert c.post("/admin/content-recalls/sync", headers=demo("admin-1")).status_code == 502


def test_pin_review_cycle_alert():
    STATE.update(rev=1, recalls=[])
    with build(transport=httpx.MockTransport(handler)) as c:
        c.post(
            "/admin/org-config",
            headers=demo("admin-1"),
            json={
                "settings": {"clinical_safety_reviewer_id": "provider-2", "content_review_months": 12},
                "accepted_by_name": "A B",
                "accepted_by_title": "CMO",
                "attestation": True,
            },
        )
        c.post(f"/content-pins/proposals/{_propose(c, 1)}/approve", headers=demo("provider-1"))
        with c.app.state.db.SessionLocal() as s:
            assert run_sweeps(s, c.app.state.cipher)["content_review_alerts"] == 0
            assert run_sweeps(s, c.app.state.cipher, utcnow() + timedelta(days=370))["content_review_alerts"] == 1
            assert s.scalars(select(ContentPin)).one().approved_by == "provider-1"
        assert [a["kind"] for a in c.get("/staff/alerts", headers=demo("provider-2")).json()] == ["content_review_due"]
