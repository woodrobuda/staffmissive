from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from staffmissive.models import Assignment, Message, MessageThread, Response

from .conftest import assign, demo


def test_assignment_submission_and_result(client):
    r = assign(client)
    assert r.status_code == 200 and r.json()["instrument_version"] == 1
    aid = r.json()["id"]
    q = client.get(f"/patient/assignments/{aid}", headers=demo("patient-1"))
    assert q.json()["questions"]["q1"] == {"min": 0, "max": 4}
    s = client.post(f"/assignments/{aid}/responses", headers=demo("patient-1"), json={"answers": {"q1": 2, "q2": 3}})
    assert s.status_code == 200 and s.json()["score"] == 5
    out = client.get(f"/provider/assignments/{aid}/result", headers=demo("provider-1"))
    assert out.status_code == 200 and out.json()["score"] == 5
    assert out.json()["submitted_at"].endswith("+00:00")
    assert client.get("/patient/assignments", headers=demo("patient-1")).json()[0]["status"] == "completed"


def test_result_not_available_before_submission(client):
    aid = assign(client).json()["id"]
    assert client.get(f"/provider/assignments/{aid}/result", headers=demo("provider-1")).status_code == 404


def test_version_pinning_survives_new_instrument_version(client):
    aid = assign(client).json()["id"]
    r = client.post(
        "/admin/instruments/wellbeing-demo/versions",
        headers=demo("admin-1"),
        json={"title": "v2", "questions": {"q1": {"min": 0, "max": 10}, "q3": {"min": 1, "max": 5}}},
    )
    assert r.status_code == 200 and r.json()["version"] == 2
    # Old assignment still validates against v1 question set
    assert (
        client.post(
            f"/assignments/{aid}/responses", headers=demo("patient-1"), json={"answers": {"q1": 9, "q3": 2}}
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/assignments/{aid}/responses", headers=demo("patient-1"), json={"answers": {"q1": 4, "q2": 4}}
        ).status_code
        == 200
    )
    new = assign(client, key="assign-0002").json()
    assert new["instrument_version"] == 2


def test_range_and_type_validation(client):
    aid = assign(client).json()["id"]
    bad = [
        {"q1": 5, "q2": 0},
        {"q1": -1, "q2": 0},
        {"q1": 1},
        {"q1": 1, "q2": 1, "q9": 1},
        {"q1": True, "q2": 1},
        {"q1": "2", "q2": 1},
        {"q1": 1.5, "q2": 1},
    ]
    for answers in bad:
        r = client.post(f"/assignments/{aid}/responses", headers=demo("patient-1"), json={"answers": answers})
        assert r.status_code == 422, answers
    assert (
        client.post(
            f"/assignments/{aid}/responses", headers=demo("patient-1"), json={"answers": {"q1": 0, "q2": 4}}
        ).status_code
        == 200
    )


def test_instrument_version_validation(client):
    r = client.post(
        "/admin/instruments/new-inst/versions",
        headers=demo("admin-1"),
        json={"title": "x", "questions": {"a": {"min": 5, "max": 1}}},
    )
    assert r.status_code == 422
    r = client.post(
        "/admin/instruments/new-inst/versions",
        headers=demo("admin-1"),
        json={"title": "x", "questions": {"a": {"min": 0, "max": 1}}},
    )
    assert r.status_code == 200 and r.json()["version"] == 1


def test_unknown_instrument(client):
    r = client.post(
        "/surveys/nope/assignments",
        headers=demo("provider-1"),
        json={"patient_id": "patient-1", "idempotency_key": "abcdefgh1"},
    )
    assert r.status_code == 404


def test_status_transitions(client):
    aid = assign(client).json()["id"]
    assert (
        client.post(f"/provider/assignments/{aid}/cancel", headers=demo("provider-1")).json()["status"] == "cancelled"
    )
    assert client.post(f"/provider/assignments/{aid}/cancel", headers=demo("provider-1")).status_code == 409
    assert (
        client.post(
            f"/assignments/{aid}/responses", headers=demo("patient-1"), json={"answers": {"q1": 1, "q2": 1}}
        ).status_code
        == 409
    )
    aid2 = assign(client, key="assign-0002").json()["id"]
    client.post(f"/assignments/{aid2}/responses", headers=demo("patient-1"), json={"answers": {"q1": 1, "q2": 1}})
    assert client.post(f"/provider/assignments/{aid2}/cancel", headers=demo("provider-1")).status_code == 409


def test_due_dates_timezone_aware(client):
    past = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    assert assign(client, due_at=past).status_code == 422
    assert assign(client, due_at="2030-01-01T00:00:00").status_code == 422  # naive rejected
    fut = (datetime.now(UTC) + timedelta(days=1)).astimezone().isoformat()
    r = assign(client, due_at=fut)
    assert r.status_code == 200
    aid = r.json()["id"]
    with client.app.state.db.SessionLocal() as s:
        a = s.get(Assignment, aid)
        assert a.due_at.tzinfo is not None
        a.due_at = datetime.now(UTC) - timedelta(seconds=1)
        s.commit()
    assert (
        client.post(
            f"/assignments/{aid}/responses", headers=demo("patient-1"), json={"answers": {"q1": 1, "q2": 1}}
        ).status_code
        == 409
    )


def test_messaging_flow_escapes_and_sanitizes(client):
    t = client.post(
        "/messages/threads",
        headers=demo("provider-1"),
        json={"patient_id": "patient-1", "subject": "<b>Hi</b>", "body": "Hello\u202e\x00 <script>x</script>"},
    )
    assert t.status_code == 200
    tid = t.json()["id"]
    assert t.json()["subject"] == "&lt;b&gt;Hi&lt;/b&gt;"
    assert (
        client.post(
            f"/messages/threads/{tid}/messages", headers=demo("patient-1"), json={"body": "Thank you"}
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/messages/threads/{tid}/messages", headers=demo("patient-1"), json={"body": "   \x00 "}
        ).status_code
        == 422
    )
    msgs = client.get(f"/messages/threads/{tid}/messages", headers=demo("provider-1")).json()
    assert msgs[0]["body"] == "Hello &lt;script&gt;x&lt;/script&gt;"
    assert msgs[1]["body"] == "Thank you"
    assert [x["id"] for x in client.get("/messages/threads", headers=demo("patient-1")).json()] == [tid]


def test_message_length_limits(client):
    r = client.post(
        "/messages/threads",
        headers=demo("provider-1"),
        json={"patient_id": "patient-1", "subject": "s", "body": "x" * 4001},
    )
    assert r.status_code == 422
    r = client.post(
        "/messages/threads",
        headers=demo("provider-1"),
        json={"patient_id": "patient-1", "subject": "s", "body": "x", "extra": 1},
    )
    assert r.status_code == 422


def _assert_encrypted_at_rest(cipher, ciphertext: bytes | None, plaintext: str) -> None:
    """Stored bytes must be ciphertext, not plaintext, and must decrypt on the app path."""
    assert ciphertext is not None
    plain = plaintext.encode("utf-8")
    assert ciphertext != plain
    # Full plaintext (or a long unique sentinel inside it) must not appear in the raw column.
    # Short tokens such as b"q1" are not used: Fernet ciphertext is url-safe base64 and can
    # contain those two bytes by chance (about once every 40 runs).
    assert plain not in ciphertext
    assert cipher.decrypt(ciphertext) == plaintext


def test_message_and_answers_encrypted_at_rest(client):
    subject = f"Secret subject {uuid4()}"
    body = f"Very secret body {uuid4()}"
    answers_plain = '{"q1":3,"q2":1}'
    t = client.post(
        "/messages/threads",
        headers=demo("provider-1"),
        json={"patient_id": "patient-1", "subject": subject, "body": body},
    )
    aid = assign(client).json()["id"]
    client.post(f"/assignments/{aid}/responses", headers=demo("patient-1"), json={"answers": {"q1": 3, "q2": 1}})
    cipher = client.app.state.cipher
    with client.app.state.db.SessionLocal() as s:
        thread = s.query(MessageThread).filter_by(id=t.json()["id"]).one()
        _assert_encrypted_at_rest(cipher, thread.subject_ciphertext, subject)
        m = s.query(Message).filter_by(thread_id=t.json()["id"]).one()
        _assert_encrypted_at_rest(cipher, m.body_ciphertext, body)
        r = s.query(Response).one()
        _assert_encrypted_at_rest(cipher, r.answers_ciphertext, answers_plain)
