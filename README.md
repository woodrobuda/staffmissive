# staffmissive

> **SYNTHETIC DATA ONLY.** staffmissive is a security-hardened reference implementation. It is **not** a
> medical device, is **not** validated for clinical use, and must **never** hold real patient data (PHI).
> Demo scores are fictional arithmetic. Nothing here is a HIPAA compliance claim.

## License & Non-Clinical Notice

Copyright 2026 Roy Woods. Licensed under the **Apache License, Version 2.0** (`LICENSE`, `NOTICE`, `THIRD_PARTY_NOTICES`).

This software is provided for research, educational, and non-clinical evaluation only. Use synthetic data only.

staffmissive is a FastAPI + SQLAlchemy API for provider/patient collaboration:

- organization-scoped accounts, server-side roles (`provider`, `patient`, `admin`)
- care relationships (admin-managed) that gate every provider↔patient interaction
- version-pinned survey instruments assigned by providers, patient submissions with strict validation
  and idempotency, provider results
- provider/patient message threads (participants only), with field-level encryption
- hash-chained, append-only audit events
- read-only consumption of patient-education content published by **[guidopress](docs/ARCHITECTURE.md#guidopress-integration)**,
  pinned to an exact revision

## AI features (optional, OFF by default, staff-side only)

staffmissive is **AI-enabled**: clinicians can get **AI-drafted reply suggestions** and **thread summaries**, but
only when the operator sets `STAFFMISSIVE_AI_ENABLED=true` (local model by default) **and** the organization
enables the `ai_staff_assist` feature. Suggestions are labelled "AI-drafted — review before sending" and are
never sent automatically; the AI never books appointments, joins video visits, infers patient understanding or
produces pre-send warnings. It sees only messages the requesting staff member can see (sensitive-labelled
messages excluded by default), respects patient opt-out, and every use is audited. Hosted model providers
require a BAA. Status appears in the startup log, the OpenAPI description, `GET /staff/ai/status`, the
admin org-config response, and the web UI overview. See [docs/AI.md](docs/AI.md).

This is separate from the optional read-only MCP server and web chat ([docs/AI_ACCESS.md](docs/AI_ACCESS.md)),
which has its own kill switch (`REPO_AI_ENABLED` / `REPO_AI_DISABLED`).

## Quick start (development)

```bash
python3.12 -m venv .venv && . .venv/bin/activate
pip install --require-hashes -r requirements-dev.txt
cp .env.example .env
# fill STAFFMISSIVE_ENCRYPTION_KEYS and STAFFMISSIVE_FINGERPRINT_KEY (commands are in .env.example)
alembic upgrade head
STAFFMISSIVE_ALLOW_DEMO_IDENTITY=true STAFFMISSIVE_SEED_DEMO_DATA=true \
  uvicorn staffmissive.main:app_factory --factory --reload
curl -H 'X-Demo-User: provider-1' localhost:8000/provider/patients
```

Run the checks:

```bash
pytest --cov            # 87 tests, ~94% branch coverage
ruff check . && ruff format --check . && mypy
bandit -c pyproject.toml -r staffmissive && pip-audit -r requirements.txt
```

Docker: `cp .env.example .env`, set secrets, then `docker compose up --build` (runs `alembic upgrade head` in a
one-shot `migrate` service first).

## Configuration

All settings come from environment variables (or `.env`, which is git-ignored). See `.env.example`.

| Variable | Purpose |
|---|---|
| `APP_ENV` | `development` \| `test` \| `staging` \| `production`. Staging/production enforce fail-closed checks. |
| `STAFFMISSIVE_DATABASE_URL` | SQLAlchemy URL (PostgreSQL in production; SQLite refused there). |
| `STAFFMISSIVE_OIDC_ISSUER` / `_AUDIENCE` / `_JWKS_URL` | OIDC validation (JWKS must be https in production). |
| `STAFFMISSIVE_OIDC_ALGORITHMS` | Allowed asymmetric algs (default `RS256`; `none`/`HS*` rejected). |
| `STAFFMISSIVE_ENCRYPTION_KEYS` | Fernet keys, comma-separated, newest first. |
| `STAFFMISSIVE_FINGERPRINT_KEY` | HMAC key (≥32 chars) for answer fingerprints. |
| `STAFFMISSIVE_ALLOW_DEMO_IDENTITY` | Enables `X-Demo-User` header **in development/test only**. |
| `STAFFMISSIVE_SEED_DEMO_DATA` | Seeds synthetic people on startup (development/test only). |
| `STAFFMISSIVE_CORS_ORIGINS` | Explicit origin allowlist; empty = CORS disabled; `*` refused in production. |
| `STAFFMISSIVE_MAX_BODY_BYTES`, `STAFFMISSIVE_RATE_LIMIT_PER_MINUTE`, `STAFFMISSIVE_TRUST_FORWARDED_FOR` | HTTP limits. |
| `STAFFMISSIVE_GUIDOPRESS_BASE_URL` | Base URL of guidopress's public read API (https in production). |
| `STAFFMISSIVE_MESSAGE_RETENTION_DAYS` | Retention window for message bodies of ended relationships. |

## Security model (summary)

- **Authentication:** OIDC bearer tokens validated against cached JWKS (strict `iss`/`aud`/`exp`/`nbf`/`iat`,
  pinned algorithm list). The token only identifies `(iss, sub)`; role and organization come from the
  `people` table. Token role claims are ignored; an `org_id` claim, if present, must match.
- **Demo identity** is impossible in staging/production: the app refuses to start.
- **Authorization:** every object access checks org + role + participant + *active* care relationship;
  failures return 404 (no existence oracle) and are audited as `denied`.
- **Data protection:** message subjects/bodies and survey answers are Fernet-encrypted at rest; answer
  fingerprints are keyed HMACs; outputs are HTML-escaped; control/bidi characters are stripped.
- **HTTP:** security headers, strict CORS, body-size limit, rate limit, no docs/stack traces in production,
  structured JSON logs that never include bodies, query strings or tokens.
- **Audit:** hash-chained events written in the same transaction as the change; `GET /admin/audit/verify`.

Details: [docs/SECURITY_HARDENING.md](docs/SECURITY_HARDENING.md), [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md).

## Web UI

A server-rendered web UI for the existing API (no JavaScript, strict CSP, CSRF-protected, loopback by
default). Install the UI-only dependency and run it next to the API:

```bash
pip install -r requirements.txt -r requirements-ui.txt
python -m staffmissive.ui          # http://127.0.0.1:8101
```

[User manual](docs/USER_MANUAL.md) ([DOCX](docs/USER_MANUAL.docx)) · [Web UI developer spec](docs/WEB_UI.md)

## Mobile care-team app

A Flutter iOS/Android client for care-team staff lives in [`mobile/`](mobile/). It uses the live staffmissive API, Keychain/Keystore secret storage, an encrypted offline outbox, and a PIN/biometric lock for shared devices. AI helpers are optional, read-only, and hidden when the backend AI switch is off. Synthetic data only.

```bash
cd mobile && flutter pub get && flutter analyze --fatal-infos && flutter test
```

Architecture: [mobile/ARCHITECTURE.md](mobile/ARCHITECTURE.md) · Threat model: [mobile/THREAT_MODEL.md](mobile/THREAT_MODEL.md) · Deployment: [mobile/DEPLOYMENT_GUIDE.md](mobile/DEPLOYMENT_GUIDE.md) · Illustrated manual: [mobile/docs/MOBILE_USER_MANUAL.md](mobile/docs/MOBILE_USER_MANUAL.md) ([DOCX](mobile/docs/MOBILE_USER_MANUAL.docx))

## Documentation

[Architecture](docs/ARCHITECTURE.md) · [Design](docs/DESIGN.md) · [API](docs/API.md) · [Condition pathway](docs/PATHWAY.md) ·
[Threat model](docs/THREAT_MODEL.md) · [Hardening](docs/SECURITY_HARDENING.md) ·
[Deployment](docs/DEPLOYMENT.md) · [Bugs fixed](docs/BUGS_FIXED.md) · [Roadmap](docs/ROADMAP.md) ·
[Provenance](docs/PROVENANCE.md) · [Security policy](SECURITY.md) ·
[AI features (staff-side assistance)](docs/AI.md) · [AI access (read-only MCP server + web chat)](docs/AI_ACCESS.md)

**AI kill switch.** AI access is off unless `REPO_AI_ENABLED=1` is set, and `REPO_AI_DISABLED=1` always forces it off, even when a model, URL or API key is configured. When it is off, the AI command exits (code 3) before touching the database or any model, no MCP tools or chat routes exist, and the application runs normally without the AI dependencies. To remove AI entirely, see [Remove AI access entirely](docs/AI_ACCESS.md#remove-ai-access-entirely).

Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0. See [LICENSE](LICENSE), [NOTICE](NOTICE), and [THIRD_PARTY_NOTICES](THIRD_PARTY_NOTICES).