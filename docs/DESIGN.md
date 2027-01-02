# Design

## Principles
1. **Deny by default, 404 on denial.** Every object lookup is scoped by organization, role, participant
   and an active care relationship. A caller cannot distinguish "doesn't exist" from "not yours".
2. **Server-side identity mapping.** Tokens authenticate `(iss, sub)` only; authorization data lives in the DB.
3. **Immutability where it matters.** Instrument versions, response rows and audit events are never updated
   by application code (except retention crypto-shredding of message bodies and key rotation re-encryption).
4. **Atomic audit.** Audit events are written in the same transaction as the change; denials are committed
   separately before the error response.
5. **Fail closed.** Unsafe production config, unreachable JWKS, missing keys → refuse.

## Domain rules
- **Care relationships** carry `organization_id`; both participants must belong to it. Only an org admin
  can create or end them. Ending one immediately revokes thread, assignment and result access.
- **Instruments** have immutable `instrument_versions`. New versions are added via
  `POST /admin/instruments/{id}/versions`; `instruments.current_version` points to the newest. An
  assignment pins `(instrument_id, instrument_version)` at creation and is always validated against it.
- **Assignment status:** `assigned → completed` (patient submission) or `assigned → cancelled` (provider).
  Anything else is `409`. Optional `due_at` must be timezone-aware and in the future; late submissions `409`.
- **Answers** are `StrictInt` (no bools, strings, floats), exactly the pinned question keys, within
  `[min, max]`. Max 100 questions.
- **Idempotency**
  - Assignments: `(provider_id, idempotency_key)` unique. A SHA-256 request fingerprint (patient, instrument,
    due_at) is stored. Same key + same fingerprint → replay (`idempotent_replay: true`); different → `409`.
    Concurrent duplicates: the unique constraint wins, the loser rolls back and replays.
  - Responses: one per assignment (unique). Fingerprint = HMAC(fingerprint_key, assignment_id + canonical
    answers). Same answers → replay; different → `409`. Same race handling.
- **Messages:** NFC-normalized, control/bidi chars stripped, blank rejected, ≤4000 chars, encrypted at rest,
  HTML-escaped on output.
- **Time:** all timestamps are UTC-aware via a `UTCDateTime` type decorator (SQLite would otherwise return
  naive datetimes); naive datetimes are rejected on write.

- **Org configuration:** strict defaults; optional features off until a named officer accepts a versioned
  configuration; locked safety minimums are code, not settings. See `ORG_CONFIGURATION.md`.
- **Staff roles:** capability table in `policy.py` (deny by default); orgs may only remove capabilities.

- **Safety flows:** emergency notice, PHQ-9/GAD-7 handling, sweeps, discharge/death and clinician departure
  are described in `SAFETY_FLOWS.md`.

- **Optional features:** see `OPTIONAL_FEATURES.md`; every flag defaults off.

## Module map
| Module | Responsibility |
|---|---|
| `config.py` | Settings + `validate_for_startup()` fail-closed checks |
| `auth.py` | JWKS cache, token validation, principal mapping, demo identity (dev only) |
| `main.py` | App factory, middleware wiring, routes, authorization helpers |
| `crypto.py` / `rotate.py` | Fernet field encryption, HMAC fingerprints, key rotation job |
| `audit.py` | Hash-chained audit append + verification |
| `middleware.py` | Security headers, body limit, rate limit, access log |
| `sanitize.py` | Text normalization and output escaping |
| `guidopress_client.py` | Optional client for guidopress's public read API |
| `retention.py` | Retention policy hook (crypto-shred old message bodies) |
| `orgconfig.py` | Org settings model, strict defaults, locked minimums |
| `policy.py` | Staff role → capability table, org restrictions |
| `safety.py` | Staff alerts, care status, clinician departure reassignment |
| `surveys.py` | Instrument scoring profiles (bands, MID, self-harm item) |
| `jobs.py` | Periodic sweeps: reminder, incomplete flags, unreviewed alerts |
| `features.py` | Optional-feature routes (break-glass, attachments, feedback, readings, export, appointments, reminders, content reading) |
| `files.py` | Attachment type sniffing and metadata stripping |
| `presend.py` | Rule-based pre-send warnings and feedback harm keywords |
| `access.py` | Shared relationship/org helpers |
| `content.py` | Pin proposals/approval, guidopress recall sync, content review-cycle alerts |
| `seed.py` | Synthetic demo data (refuses in staging/production) |
| `pathway.py` / `pathway_routes.py` | Python-only condition pathway: protocol, flags, review, release, engagement |
| `lab_simulator.py` | Synthetic lab observations for the pathway walkthrough |
| `channel.py` | Disabled-by-default outbound patient-channel adapter (stub; no live calls) |
