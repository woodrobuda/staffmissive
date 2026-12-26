# Deployment

> Synthetic data only. Do not deploy staffmissive to process real PHI.

## Build
```bash
docker build -t staffmissive:$(git rev-parse --short HEAD) .
```
Image: digest-pinned Python 3.12 slim, hash-verified dependencies, non-root, read-only code, HEALTHCHECK on `/health`.

## Required production settings
`APP_ENV=production`, PostgreSQL `STAFFMISSIVE_DATABASE_URL` (TLS), `STAFFMISSIVE_OIDC_ISSUER`,
`STAFFMISSIVE_OIDC_AUDIENCE`, `STAFFMISSIVE_OIDC_JWKS_URL` (https), `STAFFMISSIVE_ENCRYPTION_KEYS`,
`STAFFMISSIVE_FINGERPRINT_KEY` (≥32 chars). Demo identity and seeding must be `false`. The process exits with
`ConfigError` if any of these are unsafe.

## Steps
1. Provision PostgreSQL with separate migrator/app roles (see SECURITY_HARDENING.md). The runtime role
   **must be named `staffmissive_app`** and must not own the schema: migration 0006 grants it DML, revokes
   `UPDATE/DELETE/TRUNCATE` on `audit_events`, and installs append-only triggers (FIND-20261101-001).
   `deploy/postgres/init/01-roles.sh` creates it for compose. If the role is created *after* migrations
   have run, re-run the grants (`alembic downgrade 0005 && alembic upgrade head`).
2. Store secrets in your secret manager; inject as env vars.
3. Run migrations as a one-shot job with the migrator role: `alembic upgrade head`.
4. Run the API behind a TLS-terminating reverse proxy / gateway (rate limiting, WAF). Set
   `STAFFMISSIVE_TRUST_FORWARDED_FOR=true` only behind trusted proxies, and set
   `STAFFMISSIVE_TRUSTED_PROXY_HOPS` (default 1) to the number of proxies that append to `X-Forwarded-For`;
   the client address is taken that many entries from the right (FIND-20261101-009).
   Outbound response bodies are capped by `STAFFMISSIVE_GUIDOPRESS_MAX_RESPONSE_BYTES` (default 1 MiB) and
   `STAFFMISSIVE_JWKS_MAX_RESPONSE_BYTES` (default 256 KiB) (FIND-20261101-008).
5. Provision `people` rows mapping IdP `(iss, sub)` → role/org (admin tooling or SQL by an operator).
6. Schedule `python -m staffmissive.retention --apply` (e.g. daily) and periodic `GET /admin/audit/verify`
   plus external anchoring of the latest audit hash.
7. Key rotation: see SECURITY_HARDENING.md.

## Local compose
```bash
cp .env.example .env   # set POSTGRES_PASSWORD, STAFFMISSIVE_APP_DB_PASSWORD (URL-safe), STAFFMISSIVE_ENCRYPTION_KEYS, STAFFMISSIVE_FINGERPRINT_KEY
docker compose up --build
```
`migrate` connects as `$POSTGRES_USER` (schema owner); `api` connects as `staffmissive_app`. The role init
script runs only when the volume is first created; on an existing volume create the role manually.
