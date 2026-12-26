from __future__ import annotations

from datetime import timedelta

import httpx

from staffmissive.db import utcnow
from staffmissive.guidopress_client import GuidopressClient, GuidopressError
from staffmissive.models import CareRelationship, Message
from staffmissive.retention import redact_expired_messages

from .conftest import build, demo, make_settings

PUBLISHED = {
    "hydration-basics": {
        "slug": "hydration-basics",
        "title": "Hydration <basics>",
        "topic": "t",
        "audience": ["patient"],
        "revision": 3,
        "body": "Drink water.",
        "metadata": {},
        "published_at": None,
    }
}


def handler(req: httpx.Request) -> httpx.Response:
    slug = req.url.path.rsplit("/", 1)[-1]
    if req.url.path.startswith("/api/public/content/") and slug in PUBLISHED:
        return httpx.Response(200, json=PUBLISHED[slug])
    if slug == "broken":
        return httpx.Response(200, json={"oops": 1})
    return httpx.Response(404, json={"detail": "nf"})


def test_pin_exact_revision_and_read():
    with build(transport=httpx.MockTransport(handler)) as c:
        assert (
            c.post(
                "/admin/content-pins", headers=demo("admin-1"), json={"slug": "hydration-basics", "revision": 2}
            ).status_code
            == 409
        )
        r = c.post("/admin/content-pins", headers=demo("admin-1"), json={"slug": "hydration-basics", "revision": 3})
        assert r.status_code == 200 and len(r.json()["sha256"]) == 64
        # Locked minimum: patients see nothing until a clinician approves.
        assert c.get("/content/hydration-basics", headers=demo("patient-1")).status_code == 404
        pid = r.json()["proposal_id"]
        assert c.post(f"/content-pins/proposals/{pid}/approve", headers=demo("provider-1")).status_code == 200
        got = c.get("/content/hydration-basics", headers=demo("patient-1")).json()
        assert got["revision"] == 3 and got["title"] == "Hydration &lt;basics&gt;"
        # Org-scoped: clinic-2 has no pin
        assert c.get("/content/hydration-basics", headers=demo("patient-9")).status_code == 404
        # Guidopress changes do not affect pinned snapshot
        PUBLISHED["hydration-basics"] = {**PUBLISHED["hydration-basics"], "revision": 4, "body": "changed"}
        assert c.get("/content/hydration-basics", headers=demo("patient-1")).json()["body"] == "Drink water."
        assert (
            c.post(
                "/admin/content-pins", headers=demo("provider-1"), json={"slug": "hydration-basics", "revision": 4}
            ).status_code
            == 403
        )
        assert (
            c.post("/admin/content-pins", headers=demo("admin-1"), json={"slug": "Bad Slug", "revision": 1}).status_code
            == 422
        )


def test_guidopress_client_errors():
    cl = GuidopressClient("https://guidopress.example.test", transport=httpx.MockTransport(handler))
    for slug in ("missing", "broken"):
        try:
            cl.fetch_published(slug)
            raise AssertionError
        except GuidopressError:
            pass

    def down(req):
        raise httpx.ConnectError("down")

    try:
        GuidopressClient("https://c", transport=httpx.MockTransport(down)).fetch_published("x")
        raise AssertionError
    except GuidopressError:
        pass


def test_pin_without_guidopress_config():
    with build(make_settings(staffmissive_guidopress_base_url="")) as c:
        assert (
            c.post("/admin/content-pins", headers=demo("admin-1"), json={"slug": "a", "revision": 1}).status_code == 503
        )


def test_retention_redacts_only_ended_and_old(client):
    tid = client.post(
        "/messages/threads", headers=demo("provider-1"), json={"patient_id": "patient-1", "subject": "s", "body": "old"}
    ).json()["id"]
    with client.app.state.db.SessionLocal() as s:
        m = s.query(Message).filter_by(thread_id=tid).one()
        m.created_at = utcnow() - timedelta(days=400)
        s.commit()
        assert redact_expired_messages(s, 365, apply=True) == 0  # relationship still active
        rel = s.query(CareRelationship).filter_by(provider_id="provider-1").one()
        rel.active = False
        s.commit()
        assert redact_expired_messages(s, 365) == 1  # dry-run
        assert redact_expired_messages(s, 365, apply=True) == 1
        m = s.get(Message, m.id)
        assert m.body_ciphertext is None and m.redacted_at is not None
    v = client.get("/admin/audit/verify", headers=demo("admin-1")).json()
    assert v["valid"]
