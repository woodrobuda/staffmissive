# Bugs found and fixed

Found while analyzing the starter this project was built from. Running the starter's test suite on
Python 3.13 / current dependencies produced **5 errors out of 5 tests** (FK failure while seeding the
in-memory DB, plus a deprecated-API warning).

| # | Area | Bug | Fix |
|---|---|---|---|
| 1 | Tests/DB | In-memory SQLite (`sqlite://`) without `StaticPool`, and seed inserted care relationships in the same flush as people → `FOREIGN KEY constraint failed`; every test errored | `StaticPool` for in-memory DBs; seed flushes parents before children |
| 2 | Deprecated API | `@app.on_event("startup")` (deprecated) | `lifespan` context manager |
| 3 | Seed safety | Demo people/relationships seeded **on every startup in every environment**, including production | Seeding only when `STAFFMISSIVE_SEED_DEMO_DATA=true`; `seed_demo` raises in staging/production; startup check |
| 4 | Schema | `Base.metadata.create_all` at startup, no migrations | Alembic; migration/model drift test |
| 5 | Identity | Demo headers could be enabled in production; no fail-closed check | `validate_for_startup()` refuses demo identity/seeding outside dev/test |
| 6 | Identity | Bearer tokens returned 501 — no real authentication | JWKS-validated OIDC with pinned algs, strict claims, DB-mapped roles |
| 7 | Authz | Care relationships had no organization; `active_relationship` ignored org, allowing cross-org relationships to grant access | `organization_id` on relationships; every check matches caller org |
| 8 | Authz | Thread creation didn't verify the target is a `patient` | `org_person(..., "patient")` |
| 9 | Authz | Provider replies/reads didn't require an active care relationship (only patient replies did) | `authorized_thread` checks the relationship for both participants |
| 10 | Authz | `GET /messages/threads` listed threads after relationships ended | Join on active relationship |
| 11 | Authz | No endpoint to read messages; participant check logic inconsistent; non-provider/patient role check ran last | Single `authorized_thread` helper, role check first, 404 on any failure, denial audited |
| 12 | Info leak | Assignment denial returned 403 "Active care relationship required" (existence oracle across orgs) | Uniform 404 |
| 13 | Version pinning | Submission validated against `Instrument.questions_json` (mutable current definition), not the pinned version | Immutable `instrument_versions`; validation uses `(instrument_id, instrument_version)` |
| 14 | Range validation | `dict[str, int]` coerced `"2"`, `True`, `2.0`; unbounded number of keys | `StrictInt`, key pattern, max 100 answers; min ≤ max enforced for instrument definitions |
| 15 | Idempotency | Assignment replay compared only patient/instrument; concurrent duplicates hit the unique constraint → 500 | Request fingerprint; `IntegrityError` → rollback + replay |
| 16 | Idempotency | Response replay returned the stored result even when different answers were submitted; race → 500 | HMAC answer fingerprint; different → 409; race handled |
| 17 | Status | Submissions allowed regardless of status; no cancel transition; `rejected` content state unreachable | Explicit `assigned → completed/cancelled` with 409 otherwise; due dates |
| 18 | Crypto/privacy | `provenance_sha256` was an unkeyed hash of low-entropy answers (trivially brute-forceable → answers disclosed) | Keyed HMAC fingerprint; answers encrypted |
| 19 | Privacy | Message bodies stored plaintext, not sanitized/escaped | Fernet encryption, control/bidi stripping, HTML-escaped output |
| 20 | Audit | Audit written in a separate commit after the change (change could persist without audit); not tamper-evident; no org | Same-transaction audit, hash chain, org column, verify endpoint |
| 21 | Timezones | SQLite returns naive datetimes despite `DateTime(timezone=True)` | `UTCDateTime` type decorator; naive writes rejected; `AwareDatetime` inputs |
| 22 | Publishing | In-app publishing allowed same admin to author/approve/publish (no separation of duties); `published_content` could 500 on missing version; content visible to every role | Publishing removed; guidopress owns it; staffmissive pins snapshots (see ARCHITECTURE) |
| 23 | Validation | IDs/paths unconstrained; extra fields accepted | Pattern/length-limited ids, `extra="forbid"`, bounded path ints |
| 24 | Errors | Default handlers could expose stack traces / echo input | Generic 500 handler, validation errors without input |
| 25 | Tests | `test_assignment_idempotency_conflict` never tested a conflict; `test_cross_org_access_denied` accepted 200 or 401 (asserted nothing) | Real conflict and IDOR tests |
| 26 | Supply chain | Unpinned version ranges, unpinned base images, no healthcheck | Hash-pinned requirements, digest-pinned images, HEALTHCHECK |
| 27 | Audit integrity (FIND-20261101-001, pen-test static-20261101-01) | No DB-level protection: `migrate` and `api` used the same Postgres user and nothing stopped it from `UPDATE`/`DELETE`/`TRUNCATE` on `audit_events`; no Postgres CI job | Migration 0006: least-privilege `staffmissive_app` runtime role (DML only, `REVOKE UPDATE, DELETE, TRUNCATE` on `audit_events`) plus `BEFORE UPDATE OR DELETE`/`BEFORE TRUNCATE` triggers (mirrors guidopress 0001); compose runs `api` as `staffmissive_app`; `postgres-migrations` CI job runs `tests/test_audit_append_only_pg.py` and fails if it is skipped |
| 28 | Rate limiting (FIND-20261101-009) | With `STAFFMISSIVE_TRUST_FORWARDED_FOR=true` the limiter keyed on the **leftmost** (client-supplied) `X-Forwarded-For` entry, so rotating a fake leading value bypassed per-client limits | Use the entry `STAFFMISSIVE_TRUSTED_PROXY_HOPS` (default 1) from the **right**; multiple XFF headers concatenated; too few entries → socket peer |
| 29 | Outbound HTTP (FIND-20261101-008) | guidopress-fetch and JWKS clients buffered unbounded response bodies before `.json()` (memory exhaustion behind an SSRF/misconfig precondition) | Streamed reads with a byte ceiling (`staffmissive/http_limits.py`): `STAFFMISSIVE_GUIDOPRESS_MAX_RESPONSE_BYTES` (1 MiB), `STAFFMISSIVE_JWKS_MAX_RESPONSE_BYTES` (256 KiB); oversize `Content-Length` rejected up front |
| 30 | Audit coverage (FIND-20261101-002/003/004) | `GET /messages/threads`, `GET /provider/patients`, `GET /patient/assignments/{id}` not audited | Already fixed in PR #6 (`threads.list`, `patients.list`, `assignment.read`; `tests/test_org_config_roles.py`); re-verified for static-20261101-01, no further change |
