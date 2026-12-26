from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from sqlalchemy.exc import IntegrityError

from staffmissive.models import Assignment

from .conftest import assign, demo


def test_assignment_replay_returns_same(client):
    a, b = assign(client), assign(client)
    assert a.json()["id"] == b.json()["id"] and b.json()["idempotent_replay"] is True
    with client.app.state.db.SessionLocal() as s:
        assert s.query(Assignment).count() == 1


def test_assignment_key_reuse_with_different_request_conflicts(client):
    client.post(
        "/admin/care-relationships",
        headers=demo("admin-1"),
        json={"provider_id": "provider-1", "patient_id": "patient-2"},
    )
    assign(client)
    assert assign(client, patient="patient-2").status_code == 409
    assert assign(client, due_at="2099-01-01T00:00:00Z").status_code == 409


def test_keys_scoped_per_provider(client):
    a = assign(client, key="shared-key-1")
    b = assign(client, provider="provider-2", patient="patient-2", key="shared-key-1")
    assert a.status_code == b.status_code == 200 and a.json()["id"] != b.json()["id"]


def test_response_replay_and_conflict(client):
    aid = assign(client).json()["id"]
    body = {"answers": {"q1": 1, "q2": 2}}
    r1 = client.post(f"/assignments/{aid}/responses", headers=demo("patient-1"), json=body)
    r2 = client.post(f"/assignments/{aid}/responses", headers=demo("patient-1"), json=body)
    assert r1.json()["id"] == r2.json()["id"] and r2.json()["idempotent_replay"] is True
    r3 = client.post(f"/assignments/{aid}/responses", headers=demo("patient-1"), json={"answers": {"q1": 4, "q2": 4}})
    assert r3.status_code == 409


def test_concurrent_assignment_requests_create_one_row(tmp_path):
    from .conftest import build, make_settings

    with (
        build(make_settings(staffmissive_database_url=f"sqlite:///{tmp_path}/race.db")) as c,
        ThreadPoolExecutor(8) as ex,
    ):
        results = list(ex.map(lambda _: assign(c, key="race-key-01"), range(16)))
    assert all(r.status_code == 200 for r in results)
    assert len({r.json()["id"] for r in results}) == 1


def test_integrity_race_path_replays(client, monkeypatch):
    """Simulate losing the race: first lookup misses, insert hits the unique constraint."""
    first = assign(client).json()["id"]
    from sqlalchemy.orm import Session

    real_flush = Session.flush
    calls = {"n": 0}

    def flaky_flush(self, *a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise IntegrityError("insert", {}, Exception("unique"))
        return real_flush(self, *a, **k)

    # Delete-free simulation: use a new key whose replay lookup will find the pre-existing row after rollback.
    with client.app.state.db.SessionLocal() as s:
        row = s.get(Assignment, first)
        row.idempotency_key = "race-key-02"
        s.commit()
    from staffmissive import main as m

    orig = m.select

    state = {"hide": True}

    def select_hiding(*args, **kw):
        stmt = orig(*args, **kw)
        if state["hide"] and args and args[0] is Assignment:
            state["hide"] = False
            return stmt.where(Assignment.id == -1)
        return stmt

    monkeypatch.setattr(m, "select", select_hiding)
    monkeypatch.setattr(Session, "flush", flaky_flush)
    r = assign(client, key="race-key-02")
    assert r.status_code == 200 and r.json()["id"] == first and r.json()["idempotent_replay"]
