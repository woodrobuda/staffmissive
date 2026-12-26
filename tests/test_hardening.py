from __future__ import annotations

import logging

import pytest
from fastapi import HTTPException

from staffmissive.config import ConfigError, Settings
from staffmissive.seed import seed_demo

from .conftest import build, demo, make_settings


def prod(**over):
    base = {
        "app_env": "production",
        "staffmissive_allow_demo_identity": False,
        "staffmissive_database_url": "postgresql+psycopg://u:p@db/x",
        "staffmissive_oidc_jwks_url": "https://idp.example.test/jwks",
        "staffmissive_guidopress_base_url": "",
    }
    base.update(over)
    return make_settings(**base)


def test_production_valid_config_starts():
    prod().validate_for_startup()


@pytest.mark.parametrize(
    "over",
    [
        {"staffmissive_allow_demo_identity": True},
        {"staffmissive_seed_demo_data": True},
        {"staffmissive_oidc_issuer": ""},
        {"staffmissive_oidc_jwks_url": "http://idp/jwks"},
        {"staffmissive_encryption_keys": ""},
        {"staffmissive_fingerprint_key": "short"},
        {"staffmissive_database_url": "sqlite:///x.db"},
        {"staffmissive_cors_origins": "*"},
        {"staffmissive_guidopress_base_url": "http://guidopress"},
    ],
)
def test_production_fails_closed(over):
    with pytest.raises(ConfigError):
        prod(**over).validate_for_startup()


def test_create_app_refuses_demo_in_production():
    from staffmissive.main import create_app

    with pytest.raises(ConfigError):
        create_app(prod(staffmissive_allow_demo_identity=True))


def test_insecure_algorithms_rejected():
    for algs in ("none", "HS256", "RS256,none", ""):
        with pytest.raises(ValueError):
            Settings(_env_file=None, staffmissive_oidc_algorithms=algs)  # type: ignore[call-arg]


def test_seed_refuses_production():
    with pytest.raises(RuntimeError):
        seed_demo(None, prod())  # type: ignore[arg-type]


def test_security_headers(client):
    r = client.get("/health")
    for h in (
        "x-content-type-options",
        "x-frame-options",
        "content-security-policy",
        "referrer-policy",
        "strict-transport-security",
        "x-request-id",
    ):
        assert h in r.headers
    assert r.headers["cache-control"] == "no-store"


def test_body_size_limit():
    with build(make_settings(staffmissive_max_body_bytes=2048)) as c:
        r = c.post("/messages/threads", headers=demo("provider-1"), content=b'{"x":"' + b"a" * 5000 + b'"}')
        assert r.status_code == 413

        def gen():
            yield b'{"patient_id":"patient-1","subject":"s","body":"'
            for _ in range(10):
                yield b"a" * 500
            yield b'"}'

        r = c.post(
            "/messages/threads", headers={**demo("provider-1"), "content-type": "application/json"}, content=gen()
        )
        assert r.status_code == 413


def test_rate_limit():
    with build(make_settings(staffmissive_rate_limit_per_minute=3)) as c:
        codes = [c.get("/provider/patients", headers=demo("provider-1")).status_code for _ in range(5)]
        assert codes[:3] == [200] * 3 and codes[3:] == [429, 429]
        assert c.get("/health").status_code == 200


def test_cors_strict():
    with build(make_settings(staffmissive_cors_origins="https://app.example.test")) as c:
        ok = c.options(
            "/health", headers={"Origin": "https://app.example.test", "Access-Control-Request-Method": "GET"}
        )
        assert ok.headers.get("access-control-allow-origin") == "https://app.example.test"
        bad = c.options("/health", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"})
        assert "access-control-allow-origin" not in bad.headers


def test_unhandled_errors_hide_details(caplog):
    c = build()
    app = c.app

    @app.get("/boom")
    def boom():
        raise RuntimeError("secret internal detail PHI")

    with c:
        caplog.set_level(logging.ERROR)
        c2 = type(c)(app, raise_server_exceptions=False)
        r = c2.get("/boom")
    assert r.status_code == 500 and r.json() == {"detail": "Internal server error"}
    assert "secret internal detail" not in r.text


def test_validation_errors_do_not_echo_input(client):
    r = client.post(
        "/messages/threads",
        headers=demo("provider-1"),
        json={"patient_id": "patient-1", "subject": "s", "body": "SENSITIVE" * 1000},
    )
    assert r.status_code == 422 and "SENSITIVE" not in r.text


def test_access_log_has_no_bodies_or_queries(client, capsys):
    client.post(
        "/messages/threads?token=abc",
        headers=demo("provider-1"),
        json={"patient_id": "patient-1", "subject": "s", "body": "LOGPROBE"},
    )
    out = capsys.readouterr().out
    assert "LOGPROBE" not in out and "token=abc" not in out


def test_docs_disabled_in_production():
    from fastapi.testclient import TestClient

    from staffmissive.main import create_app

    with TestClient(create_app(prod())) as c:
        assert c.get("/docs").status_code == 404
        assert c.get("/openapi.json").status_code == 404
        assert c.get("/provider/patients", headers=demo("provider-1")).status_code == 401


def test_oidc_not_configured_returns_503():
    with build(make_settings(staffmissive_oidc_issuer="")) as c:
        assert c.get("/provider/patients", headers={"Authorization": "Bearer x.y.z"}).status_code == 503


def test_logging_formatter_drops_unknown_extras():
    import json

    from staffmissive.logging_config import JsonFormatter

    rec = logging.LogRecord("x", logging.INFO, "f", 1, "m", None, None)
    rec.body = "PHI"
    rec.route = "/r"
    out = json.loads(JsonFormatter().format(rec))
    assert "body" not in out and out["route"] == "/r"


def test_http_exception_passthrough():
    assert HTTPException(404).status_code == 404
