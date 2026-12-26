from __future__ import annotations

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec, rsa

from staffmissive.auth import JWKSCache

from .conftest import AUD, FetchCounter, bearer, build, demo, jwks_doc, make_settings, make_token


def test_valid_token_maps_role_from_db(client):
    r = client.get("/provider/patients", headers=bearer("sub-provider-1"))
    assert r.status_code == 200
    assert [p["id"] for p in r.json()] == ["patient-1"]


@pytest.mark.parametrize(
    "kw",
    [
        {"exp_in": -120},  # expired (beyond 30s leeway)
        {"aud": "someone-else"},  # wrong audience
        {"iss": "https://evil.example"},  # wrong issuer
        {"nbf_in": 600},  # not yet valid
        {"kid": "unknown-kid"},  # unknown key
        {"key": rsa.generate_private_key(public_exponent=65537, key_size=2048)},  # wrong signer
    ],
)
def test_invalid_tokens_rejected(client, kw):
    assert client.get("/provider/patients", headers=bearer("sub-provider-1", **kw)).status_code == 401


def test_alg_none_rejected(client):
    tok = jwt.encode(
        {"sub": "sub-provider-1", "iss": "x", "aud": AUD}, None, algorithm="none", headers={"kid": "test-key-1"}
    )
    assert client.get("/provider/patients", headers={"Authorization": f"Bearer {tok}"}).status_code == 401


def test_hs256_key_confusion_rejected(client):
    tok = jwt.encode({"sub": "sub-provider-1"}, "secret" * 8, algorithm="HS256", headers={"kid": "test-key-1"})
    assert client.get("/provider/patients", headers={"Authorization": f"Bearer {tok}"}).status_code == 401


def test_wrong_alg_es256_not_pinned(client):
    key = ec.generate_private_key(ec.SECP256R1())
    tok = make_token("sub-provider-1", key=key, alg="ES256")
    assert client.get("/provider/patients", headers={"Authorization": f"Bearer {tok}"}).status_code == 401


def test_missing_required_claim():
    import time

    from .conftest import _RSA

    tok = jwt.encode(
        {"sub": "sub-provider-1", "iss": "https://idp.example.test", "aud": AUD, "exp": int(time.time()) + 60},
        _RSA,
        algorithm="RS256",
        headers={"kid": "test-key-1"},
    )
    with build() as c:
        assert c.get("/provider/patients", headers={"Authorization": f"Bearer {tok}"}).status_code == 401


def test_malformed_tokens(client):
    for h in ("Bearer", "Bearer not.a.jwt", "Basic abc", "Bearer a.b"):
        assert client.get("/provider/patients", headers={"Authorization": h}).status_code == 401


def test_unprovisioned_subject_forbidden(client):
    assert client.get("/provider/patients", headers=bearer("sub-nobody")).status_code == 403


def test_client_role_claims_are_ignored(client):
    # Patient token claiming provider role / admin must not elevate.
    h = bearer("sub-patient-1", extra={"role": "provider", "roles": ["admin"]})
    assert client.get("/provider/patients", headers=h).status_code == 403


def test_org_hint_mismatch_rejected(client):
    h = bearer("sub-provider-1", extra={"org_id": "clinic-2"})
    assert client.get("/provider/patients", headers=h).status_code == 403


def test_jwks_cached_and_refetched_on_unknown_kid():
    f = FetchCounter(jwks_doc())
    cache = JWKSCache("https://x", ttl=300, fetcher=f, min_refresh=0)
    assert cache.get("test-key-1") is not None
    assert cache.get("test-key-1") is not None
    assert f.calls == 1
    assert cache.get("rotated") is None
    assert f.calls == 2


def test_jwks_unavailable_fails_closed():
    def boom(url):
        raise RuntimeError("down")

    with build(fetcher=boom) as c:
        assert c.get("/provider/patients", headers=bearer("sub-provider-1")).status_code == 503


def test_demo_identity_disabled_when_flag_off():
    with build(make_settings(staffmissive_allow_demo_identity=False)) as c:
        assert c.get("/provider/patients", headers=demo("provider-1")).status_code == 401


def test_no_credentials(client):
    assert client.get("/provider/patients").status_code == 401


def test_inactive_user_rejected(client):
    from staffmissive.models import Person

    with client.app.state.db.SessionLocal() as s:
        s.get(Person, "provider-1").is_active = False
        s.commit()
    assert client.get("/provider/patients", headers=bearer("sub-provider-1")).status_code == 403
    assert client.get("/provider/patients", headers=demo("provider-1")).status_code == 401
