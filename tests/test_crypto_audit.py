from __future__ import annotations

import pytest
from cryptography.fernet import Fernet

from staffmissive.audit import verify_chain
from staffmissive.crypto import FieldCipher
from staffmissive.models import AuditEvent, Message
from staffmissive.rotate import rotate_all

from .conftest import assign, demo


def test_encrypt_roundtrip_and_tamper():
    c = FieldCipher([Fernet.generate_key().decode()], "k" * 40)
    tok = c.encrypt("synthetic note")
    assert c.decrypt(tok) == "synthetic note"
    with pytest.raises(ValueError):
        c.decrypt(tok[:-4] + b"AAAA")


def test_key_rotation():
    old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    c_old = FieldCipher([old], "k" * 40)
    tok = c_old.encrypt("hello")
    c_both = FieldCipher([new, old], "k" * 40)
    assert c_both.decrypt(tok) == "hello"
    rotated = c_both.rotate(tok)
    assert FieldCipher([new], "k" * 40).decrypt(rotated) == "hello"
    with pytest.raises(ValueError):
        FieldCipher([new], "k" * 40).decrypt(tok)


def test_fingerprint_is_keyed():
    a, b = (
        FieldCipher([Fernet.generate_key().decode()], "a" * 40),
        FieldCipher([Fernet.generate_key().decode()], "b" * 40),
    )
    assert a.fingerprint("x") != b.fingerprint("x") and len(a.fingerprint("x")) == 64


def test_cipher_requires_keys():
    with pytest.raises(ValueError):
        FieldCipher([], "k")
    with pytest.raises(ValueError):
        FieldCipher([Fernet.generate_key().decode()], "")


def test_rotate_all_reencrypts_db(client):
    client.post(
        "/messages/threads", headers=demo("provider-1"), json={"patient_id": "patient-1", "subject": "s", "body": "b"}
    )
    new = Fernet.generate_key().decode()
    old_cipher = client.app.state.cipher
    both = FieldCipher([new, client.app.state.settings.encryption_keys[0]], "f" * 40)
    with client.app.state.db.SessionLocal() as s:
        assert rotate_all(s, both) == 2
        m = s.query(Message).one()
        assert FieldCipher([new], "f" * 40).decrypt(m.body_ciphertext) == "b"
        with pytest.raises(ValueError):
            FieldCipher([client.app.state.settings.encryption_keys[0]], "f" * 40).decrypt(m.body_ciphertext)
    assert old_cipher is client.app.state.cipher


def test_audit_chain_valid_and_detects_tampering(client):
    aid = assign(client).json()["id"]
    client.post(f"/assignments/{aid}/responses", headers=demo("patient-1"), json={"answers": {"q1": 1, "q2": 1}})
    client.get(f"/provider/assignments/{aid}/result", headers=demo("provider-1"))
    v = client.get("/admin/audit/verify", headers=demo("admin-1")).json()
    assert v["valid"] and v["checked"] >= 3
    with client.app.state.db.SessionLocal() as s:
        ev = s.query(AuditEvent).order_by(AuditEvent.id).all()[1]
        ev.actor_id = "someone-else"
        s.commit()
        st = verify_chain(s)
        assert not st.valid and st.first_bad_id == ev.id


def test_audit_detects_deletion(client):
    assign(client)
    assign(client, key="assign-0002")
    assign(client, key="assign-0003")
    with client.app.state.db.SessionLocal() as s:
        mid = s.query(AuditEvent).order_by(AuditEvent.id).all()[1]
        s.delete(mid)
        s.commit()
        assert not verify_chain(s, batch=1).valid


def test_audit_contains_no_free_text(client):
    client.post(
        "/messages/threads",
        headers=demo("provider-1"),
        json={"patient_id": "patient-1", "subject": "PHI-SUBJECT", "body": "PHI-BODY"},
    )
    with client.app.state.db.SessionLocal() as s:
        for e in s.query(AuditEvent).all():
            assert "PHI" not in f"{e.action}{e.resource_id}{e.resource_type}"
