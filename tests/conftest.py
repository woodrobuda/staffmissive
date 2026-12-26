from __future__ import annotations

import importlib.util
import json
import time
from collections.abc import Iterator
from typing import Any

import jwt
import pytest
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from staffmissive.config import Settings
from staffmissive.db import Base
from staffmissive.main import create_app
from staffmissive.seed import DEMO_ISSUER, seed_demo

# The AI layer is optional. Without the 'ai' dependencies (the MCP SDK), only the SDK-based AI tests are
# skipped; the application tests and tests/test_ai_kill_switch.py still run.
collect_ignore = [] if importlib.util.find_spec("mcp") else ["test_ai_core.py", "test_ai_adapter.py"]

AUD = "staffmissive-api"
KID = "test-key-1"
_RSA = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def jwks_doc(key: Any = _RSA, kid: str = KID) -> dict[str, Any]:
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    jwk.update({"kid": kid, "use": "sig", "alg": "RS256"})
    return {"keys": [jwk]}


def make_token(
    sub: str = "sub-provider-1",
    *,
    key: Any = _RSA,
    kid: str = KID,
    alg: str = "RS256",
    iss: str = DEMO_ISSUER,
    aud: str = AUD,
    exp_in: int = 300,
    nbf_in: int = 0,
    extra: dict[str, Any] | None = None,
) -> str:
    now = int(time.time())
    claims: dict[str, Any] = {
        "sub": sub,
        "iss": iss,
        "aud": aud,
        "iat": now,
        "nbf": now + nbf_in,
        "exp": now + exp_in,
        **(extra or {}),
    }
    return jwt.encode(claims, key, algorithm=alg, headers={"kid": kid})


def bearer(sub: str, **kw: Any) -> dict[str, str]:
    return {"Authorization": f"Bearer {make_token(sub, **kw)}"}


def demo(user: str) -> dict[str, str]:
    return {"X-Demo-User": user}


def make_settings(**over: Any) -> Settings:
    base: dict[str, Any] = {
        "app_env": "test",
        "staffmissive_database_url": "sqlite://",
        "staffmissive_allow_demo_identity": True,
        "staffmissive_oidc_issuer": DEMO_ISSUER,
        "staffmissive_oidc_audience": AUD,
        "staffmissive_oidc_jwks_url": "https://idp.example.test/jwks",
        "staffmissive_encryption_keys": Fernet.generate_key().decode(),
        "staffmissive_fingerprint_key": "f" * 40,
        "staffmissive_rate_limit_per_minute": 10_000,
        "staffmissive_guidopress_base_url": "https://guidopress.example.test",
    }
    base.update(over)
    return Settings(_env_file=None, **base)  # type: ignore[call-arg]


class FetchCounter:
    def __init__(self, doc: dict[str, Any]) -> None:
        self.doc, self.calls = doc, 0

    def __call__(self, url: str) -> dict[str, Any]:
        self.calls += 1
        return self.doc


def build(settings: Settings | None = None, fetcher: Any = None, transport: Any = None) -> TestClient:
    app = create_app(
        settings or make_settings(), jwks_fetcher=fetcher or FetchCounter(jwks_doc()), guidopress_transport=transport
    )
    Base.metadata.create_all(app.state.db.engine)
    with app.state.db.SessionLocal() as s:
        seed_demo(s, app.state.settings)
    return TestClient(app)


@pytest.fixture()
def client() -> Iterator[TestClient]:
    with build() as c:
        yield c


def assign(
    c: TestClient, provider: str = "provider-1", patient: str = "patient-1", key: str = "assign-0001", **extra: Any
) -> Any:
    return c.post(
        "/surveys/wellbeing-demo/assignments",
        headers=demo(provider),
        json={"patient_id": patient, "idempotency_key": key, **extra},
    )
