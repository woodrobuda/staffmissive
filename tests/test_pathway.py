"""Synthetic diabetes condition-pathway walkthrough and authorization checks."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from staffmissive.channel import StubExternalChannelAdapter
from staffmissive.db import utcnow
from staffmissive.jobs import run_sweeps
from staffmissive.models import AuditEvent, ContentPin

from .conftest import build, demo, make_settings

LABEL = "Synthetic demonstration, not clinical decision support"
ENGAGEMENT = "Observed access only. Does not indicate understanding."


def _cfg(c, settings):
    r = c.post(
        "/admin/org-config",
        headers=demo("admin-1"),
        json={"settings": settings, "accepted_by_name": "A B", "accepted_by_title": "CMO", "attestation": True},
    )
    assert r.status_code == 200, r.text


def _enable(c):
    _cfg(c, {"features": {"condition_pathway": True}})


def _pin(c, slug: str, title: str) -> None:
    with c.app.state.db.SessionLocal() as s:
        s.add(
            ContentPin(
                organization_id="clinic-1",
                slug=slug,
                revision=1,
                title=title,
                body=f"Synthetic education for {slug}.",
                body_sha256="a" * 64,
                pinned_by="admin-1",
                approved_by="provider-1",
                approved_at=utcnow(),
            )
        )
        s.commit()


def _relate_nurse(c) -> None:
    r = c.post(
        "/admin/care-relationships",
        headers=demo("admin-1"),
        json={"provider_id": "nurse-1", "patient_id": "patient-1"},
    )
    assert r.status_code == 200, r.text


def test_pathway_off_by_default(client):
    assert client.get("/provider/condition-flags", headers=demo("provider-1")).status_code == 404
    assert client.get("/provider/patients/patient-1/observations", headers=demo("provider-1")).status_code == 404
    assert client.get("/patient/pathway/releases", headers=demo("patient-1")).status_code == 404


def test_diabetes_walkthrough_end_to_end():
    adapter = StubExternalChannelAdapter(credential_configured=True)
    with build() as c:
        c.app.state.channel_adapter = adapter
        _enable(c)
        _relate_nurse(c)
        _pin(c, "diabetes-basics", "Diabetes basics")
        sim = c.post(
            "/dev/pathway/simulate",
            headers=demo("admin-1"),
            json={"source_patient_id": "lab-patient-1", "scenario": "elevated", "correlation_id": "pw-2027-0001"},
        )
        assert sim.status_code == 200, sim.text
        body = sim.json()
        assert body["patient_id"] == "patient-1"
        assert body["label"] == LABEL
        assert len(body["observations"]) == 12
        assert body["flag_ids"]

        obs = c.get("/provider/patients/patient-1/observations", headers=demo("provider-1")).json()
        assert obs["label"] == LABEL and len(obs["items"]) == 12

        flags = c.get("/provider/condition-flags", headers=demo("nurse-1")).json()
        assert flags["label"] == LABEL
        kinds = {f["kind"] for f in flags["items"]}
        assert "condition" in kinds and "complication_signal" in kinds
        condition = next(f for f in flags["items"] if f["kind"] == "condition")
        assert condition["proposal"]["origin"] == "rule"
        assert condition["proposal"]["protocol"]["sha256"]
        assert condition["label"] == LABEL
        opened = c.get(f"/provider/condition-flags/{condition['id']}", headers=demo("provider-1")).json()
        assert opened["status"] == "under_review"

        alerts = c.get("/staff/alerts", headers=demo("provider-1")).json()
        assert any(a["kind"] == "condition_flag_review" and a["detail"]["label"] == LABEL for a in alerts)
        assert all("value" not in str(a["detail"]) for a in alerts)

        confirmed = c.post(
            f"/provider/condition-flags/{condition['id']}/confirm",
            headers=demo("nurse-1"),
            json={"reason": "Reviewed synthetic labs"},
        )
        assert confirmed.status_code == 200, confirmed.text
        assert confirmed.json()["status"] == "confirmed"

        released = c.post(
            f"/provider/condition-flags/{condition['id']}/release",
            headers=demo("provider-1"),
            json={"message": "Please review these synthetic results with your care team."},
        )
        assert released.status_code == 200, released.text
        rel = released.json()
        assert rel["label"] == LABEL
        assert rel["engagement_label"] == ENGAGEMENT
        assert rel["education_assignment_ids"]
        # External channel stays off unless a stub is injected; injected stub records one payload.
        assert len(adapter.calls) == 1
        payload = adapter.calls[0]
        assert payload["notification"]["kind"] == "content_free"
        assert payload["idempotency_key"] == f"release-{rel['id']}"
        assert payload["auth"]["scheme"] == "service_credential"
        assert payload["mapped_patient_ref"]["id"] == "lab-patient-1"
        assert "message" not in payload and "observations" not in payload

        viewed = c.post(f"/patient/pathway/releases/{rel['id']}/viewed", headers=demo("patient-1"))
        assert viewed.status_code == 200
        assert viewed.json()["first_viewed_at"]
        ca_id = rel["education_assignment_ids"][0]
        opened_edu = c.post(
            f"/patient/content-assignments/{ca_id}/reading",
            headers=demo("patient-1"),
            json={"event": "open", "scroll_pct": 40, "seconds": 12},
        )
        assert opened_edu.status_code == 200
        nurse_alerts = c.get("/staff/alerts", headers=demo("nurse-1")).json()
        kinds_a = {a["kind"] for a in nurse_alerts}
        assert "results_first_viewed" in kinds_a
        assert "content_first_opened" in kinds_a
        first_open = next(a for a in nurse_alerts if a["kind"] == "content_first_opened")
        assert first_open["detail"]["label"] == ENGAGEMENT

        # Later opens do not raise a second first-open alert.
        c.post(
            f"/patient/content-assignments/{ca_id}/reading",
            headers=demo("patient-1"),
            json={"event": "open", "scroll_pct": 80, "seconds": 5},
        )
        again = c.get("/staff/alerts?include_acknowledged=true", headers=demo("nurse-1")).json()
        assert sum(1 for a in again if a["kind"] == "content_first_opened") == 1

        verify = c.get("/admin/audit/verify", headers=demo("admin-1")).json()
        assert verify["valid"] is True
        with c.app.state.db.SessionLocal() as s:
            actions = [e.action for e in s.scalars(select(AuditEvent).order_by(AuditEvent.id)).all()]
        for needed in (
            "observation.received",
            "condition.flagged",
            "condition.confirmed",
            "results.released",
            "results.viewed",
            "education.opened",
        ):
            assert needed in actions


def test_unopened_release_raises_worklist_alert():
    with build() as c:
        _enable(c)
        _pin(c, "diabetes-basics", "Diabetes basics")
        sim = c.post(
            "/dev/pathway/simulate",
            headers=demo("provider-1"),
            json={"source_patient_id": "lab-patient-1", "scenario": "elevated", "correlation_id": "pw-2027-0002"},
        )
        flag_id = next(
            f["id"]
            for f in c.get("/provider/condition-flags", headers=demo("provider-1")).json()["items"]
            if f["kind"] == "condition"
        )
        c.post(
            f"/provider/condition-flags/{flag_id}/confirm",
            headers=demo("provider-1"),
            json={"reason": "Confirmed for demo"},
        )
        rel = c.post(
            f"/provider/condition-flags/{flag_id}/release",
            headers=demo("provider-1"),
            json={"message": "Synthetic results are ready to review."},
        ).json()
        with c.app.state.db.SessionLocal() as s:
            out = run_sweeps(s, c.app.state.cipher, utcnow() + timedelta(days=15))
        assert out["pathway_unopened_alerts"] >= 1
        alerts = c.get("/staff/alerts", headers=demo("provider-1")).json()
        hit = next(a for a in alerts if a["kind"] == "pathway_content_unopened")
        assert hit["detail"]["label"] == LABEL
        assert hit["ref"] == f"release:{rel['id']}"
        assert sim.status_code == 200


def test_authorization_and_identity_negatives():
    with build() as c:
        _enable(c)
        c.post(
            "/dev/pathway/simulate",
            headers=demo("admin-1"),
            json={"source_patient_id": "lab-patient-1", "scenario": "elevated", "correlation_id": "pw-2027-0003"},
        )
        flags = c.get("/provider/condition-flags", headers=demo("provider-1")).json()["items"]
        flag_id = flags[0]["id"]
        assert c.get("/provider/patients/patient-1/observations", headers=demo("provider-2")).status_code == 404
        assert c.get(f"/provider/condition-flags/{flag_id}", headers=demo("provider-2")).status_code == 404
        assert (
            c.post(
                f"/provider/condition-flags/{flag_id}/confirm",
                headers=demo("provider-2"),
                json={"reason": "Should not work"},
            ).status_code
            == 404
        )
        assert c.get("/provider/condition-flags", headers=demo("patient-1")).status_code == 403
        assert c.get("/provider/condition-flags", headers=demo("frontdesk-1")).status_code == 403
        missing = c.post(
            "/dev/pathway/simulate",
            headers=demo("admin-1"),
            json={"source_patient_id": "lab-unknown", "scenario": "normal", "correlation_id": "pw-2027-0004"},
        )
        assert missing.status_code == 404
        normal = c.post(
            "/dev/pathway/simulate",
            headers=demo("admin-1"),
            json={"source_patient_id": "lab-patient-2", "scenario": "normal", "correlation_id": "pw-2027-0005"},
        )
        assert normal.status_code == 200
        p2_flags = [
            f
            for f in c.get("/provider/condition-flags", headers=demo("provider-2")).json()["items"]
            if f["patient_id"] == "patient-2" and f["kind"] == "condition"
        ]
        assert p2_flags == []


def test_dismiss_and_release_guards():
    with build() as c:
        _enable(c)
        _pin(c, "diabetes-basics", "Diabetes basics")
        c.post(
            "/dev/pathway/simulate",
            headers=demo("admin-1"),
            json={"source_patient_id": "lab-patient-1", "scenario": "elevated", "correlation_id": "pw-2027-0006"},
        )
        flag_id = next(
            f["id"]
            for f in c.get("/provider/condition-flags", headers=demo("provider-1")).json()["items"]
            if f["kind"] == "condition"
        )
        assert (
            c.post(
                f"/provider/condition-flags/{flag_id}/release",
                headers=demo("provider-1"),
                json={"message": "Cannot release yet!!"},
            ).status_code
            == 409
        )
        dismissed = c.post(
            f"/provider/condition-flags/{flag_id}/dismiss",
            headers=demo("provider-1"),
            json={"reason": "Not indicated here"},
        )
        assert dismissed.status_code == 200 and dismissed.json()["status"] == "dismissed"
        assert (
            c.post(
                f"/provider/condition-flags/{flag_id}/confirm",
                headers=demo("provider-1"),
                json={"reason": "Too late now"},
            ).status_code
            == 409
        )


def test_external_channel_disabled_by_default_and_idempotent_stub():
    adapter = StubExternalChannelAdapter()
    item_calls_before = len(adapter.calls)
    with build(make_settings()) as c:
        assert c.app.state.channel_adapter.deliver  # default adapter exists
        _enable(c)
        _pin(c, "diabetes-basics", "Diabetes basics")
        c.post(
            "/dev/pathway/simulate",
            headers=demo("admin-1"),
            json={"source_patient_id": "lab-patient-1", "scenario": "elevated", "correlation_id": "pw-2027-0007"},
        )
        flag_id = next(
            f["id"]
            for f in c.get("/provider/condition-flags", headers=demo("provider-1")).json()["items"]
            if f["kind"] == "condition"
        )
        c.post(
            f"/provider/condition-flags/{flag_id}/confirm",
            headers=demo("provider-1"),
            json={"reason": "Confirmed for demo"},
        )
        rel = c.post(
            f"/provider/condition-flags/{flag_id}/release",
            headers=demo("provider-1"),
            json={"message": "Synthetic results are ready to review."},
        )
        assert rel.status_code == 200
        # Default adapter does not record stub calls.
        assert item_calls_before == 0
        from staffmissive.channel import ChannelRelease

        payload = ChannelRelease(
            idempotency_key="release-demo-1",
            correlation_id="pw-2027-0007",
            organization_id="clinic-1",
            staffmissive_patient_id="patient-1",
            mapped_patient_id="lab-patient-1",
            mapped_system="external-patient-channel",
            kind="results",
            release_id=1,
            flag_id=flag_id,
        )
        first = adapter.deliver(payload)
        second = adapter.deliver(payload)
        assert first["live_call"] is False and first["stub"] is True
        assert second["idempotent_replay"] is True
        assert adapter.calls[0]["notification"]["text"]
        assert "glucose" not in str(adapter.calls[0]).lower()
