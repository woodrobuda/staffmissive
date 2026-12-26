# Security hardening

## Identity
- `auth.TokenValidator`: header `alg` must be in `STAFFMISSIVE_OIDC_ALGORITHMS` (asymmetric only; config
  rejects `none`/`HS*`), `kid` required, key from `JWKSCache` (TTL default 300 s, throttled refetch on unknown
  `kid` for IdP rotation, fail-closed 503 if unreachable). `jwt.decode` requires `exp, iat, iss, aud, sub`,
  verifies `nbf`, 30 s leeway.
- Principal = `people` row matched on `(oidc_issuer, oidc_subject)`; inactive/unprovisioned → 403.
- Demo identity (`X-Demo-User`) only when `STAFFMISSIVE_ALLOW_DEMO_IDENTITY=true` **and** `APP_ENV` is
  development/test; `validate_for_startup()` raises `ConfigError` otherwise, so the process never starts.

## Authorization
Helper functions in `main.py` (`active_relationship`, `org_person`, `authorized_thread`,
`_patient_assignment`) centralize org + role + participant + active relationship checks. Covered by
`tests/test_authz.py` (cross-org, cross-patient, ended relationship, role, admin scope).

## Data protection
- Fernet (AES-128-CBC + HMAC-SHA256) via `MultiFernet` for message subjects/bodies and survey answers.
- **Key rotation:** prepend new key to `STAFFMISSIVE_ENCRYPTION_KEYS` → deploy → `python -m staffmissive.rotate`
  → remove old key → deploy. Store keys in a secret manager/KMS; never in images or git.
- `STAFFMISSIVE_FINGERPRINT_KEY` is separate from encryption keys; rotating it changes future fingerprints only
  (replays of pre-rotation submissions would then 409 — acceptable, documented).
- Without keys in development, an ephemeral key is generated with a warning; production refuses to start.

## HTTP
Security headers (CSP `default-src 'none'`, `nosniff`, `DENY`, `no-referrer`, HSTS, COOP/CORP,
`cache-control: no-store`), CORS allowlist without credentials, bounded body buffering (also for chunked
requests), per-client fixed-window rate limit (`X-Forwarded-For` honored only if explicitly trusted),
generic 500 handler, validation errors without input echo, docs/OpenAPI disabled in production,
`--no-server-header`.

## Logging
JSON logs with an allowlist of fields (`request_id, method, route template, status, duration_ms`). No query
strings, headers, bodies or tokens. uvicorn access log disabled.

## Database
- Schema via Alembic only (`alembic upgrade head`); a test asserts migrations == models.
- **Least privilege (PostgreSQL):**
  ```sql
  CREATE ROLE staffmissive_migrator LOGIN;  -- owns schema; used only by the migrate job
  CREATE ROLE staffmissive_app LOGIN;       -- used by the API
  GRANT USAGE ON SCHEMA public TO staffmissive_app;
  GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA public TO staffmissive_app;
  GRANT DELETE ON messages TO staffmissive_app;            -- only if retention deletes are adopted
  REVOKE UPDATE, DELETE ON audit_events FROM staffmissive_app;  -- append-only
  GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO staffmissive_app;
  ```
  Use TLS (`sslmode=verify-full`), encrypted storage, and PITR backups.
- Audit hash chain appends take `pg_advisory_xact_lock` to serialize; periodically export the head hash to
  an external write-once store to defend against whole-chain rewrites.

## Retention
`python -m staffmissive.retention [--apply]` crypto-shreds message bodies older than
`STAFFMISSIVE_MESSAGE_RETENTION_DAYS` for ended relationships and audits each redaction. Extend
`retention.py` for responses or legal-hold rules.

## Supply chain / CI
Hash-pinned `requirements*.txt` (pip-tools), digest-pinned base images, Dependabot, CI: ruff, mypy (strict),
bandit, pip-audit, pytest (coverage ≥ 90 %), CodeQL (security-extended), Docker build.

GitHub Actions are pinned to full commit SHAs with the release in a trailing comment
(`uses: actions/checkout@<40-hex sha> # v4.4.0`) in `ci.yml`, `codeql.yml` and `security-scan.yml`, so a
re-tagged or compromised upstream action cannot change what CI runs (fixes **FIND-20261101-007**, pen-test
static-20261101-01, SUPPLY-03). Resolve new SHAs with `gh api repos/<owner>/<action>/commits/<tag> -q .sha`;
Dependabot keeps SHA pins and their version comments up to date.

## Container
Digest-pinned `python:3.12-slim-bookworm`, non-root uid 10001, read-only app files, HEALTHCHECK; compose:
`read_only`, `cap_drop: ALL`, `no-new-privileges`, tmpfs `/tmp`, DB not exposed, API bound to 127.0.0.1,
secrets required via `${VAR:?}`.
