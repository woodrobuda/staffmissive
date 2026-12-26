# staffmissive mobile architecture

Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.

> **SYNTHETIC DATA ONLY.** The care-team mobile client is a research / non-clinical companion to the staffmissive API. It is not a medical device and must never hold real PHI.

## Stack choice: Flutter

The care-team client is written in **Flutter (Dart)** for iOS and Android.

| Need | Why Flutter |
|---|---|
| Strong typing | Dart null safety and explicit models match the staffmissive JSON contract. |
| Hardware-backed secrets | `flutter_secure_storage` maps to iOS Keychain and Android Keystore. |
| Encrypted local store | AES-256-GCM cache/outbox with the data key held only in Keychain/Keystore. SQLCipher remains a documented production option for a later native SQLite binding. |
| UI polish and accessibility | Material 3, Dynamic Type clamp to 200%, 48dp targets, semantic labels. |
| Linux CI | `flutter analyze --fatal-infos` and `flutter test` run on Ubuntu without a device. |
| Native builds | Android APK/AAB on Linux; iOS archive on macOS with `--no-codesign` in CI. |

React Native and Kotlin Multiplatform were not selected: Flutter gives one typed client, one test runner, and first-class Keychain/Keystore plugins without a second UI runtime.

## Module layout

```
mobile/
  lib/core/          config, TLS policy, validation, redacting logger
  lib/security/      Keychain/Keystore secret store, PIN/biometric session lock
  lib/storage/       AES-256-GCM encrypted local cache
  lib/api/           live HTTP client + synthetic in-memory backend
  lib/sync/          durable outbox and conflict state machine
  lib/state/         care-team controller
  lib/ui/            inbox, threads, handoff, escalation, settings
  android/ ios/      FLAG_SECURE, ATS, backup exclusion, pinning hooks
  test/              unit, widget, and workflow tests
```

## Live staffmissive API alignment

The mobile client talks to the **existing** Python/Rust HTTP API. It does not add server routes. Frozen Python reference paths are unchanged.

Auth (production): `Authorization: Bearer <OIDC access token>`.  
Auth (development/test only): `X-Demo-User` when the operator enables demo identity. The app never offers demo identity in release builds.

Denied object access returns **404**. Roles used by this app: `provider`, `nurse`, `front_desk`, `admin`. Patient role is refused at sign-in.

| Method | Path | Mobile use |
|---|---|---|
| GET | `/health` | Liveness |
| GET | `/me` | Role and capabilities |
| GET | `/provider/patients` | Care-relationship patient ids |
| GET | `/messages/threads` | Inbox threads |
| GET | `/messages/threads/{id}/messages` | Thread view (HTML-unescaped for display) |
| POST | `/messages/threads` | New thread |
| POST | `/messages/threads/{id}/messages` | Reply (`body`, `sensitive`) |
| GET | `/staff/alerts` | Triage queue (`priority`: normal/high/urgent) |
| POST | `/staff/alerts/{id}/acknowledge` | Idempotent acknowledgement |
| GET | `/provider/assignments` | Worklist |
| GET | `/safety/minimums` | Emergency notice |
| GET | `/content/{slug}` | Optional guidopress pinned snapshot (read-only) |
| GET | `/staff/ai/status` | Hide AI UI when disabled |
| POST | `/staff/ai/threads/{id}/summary` | Optional read-only summary |
| POST | `/staff/ai/threads/{id}/reply-suggestion` | Optional draft; never auto-sent |

There are **no** dedicated `/triage`, `/handoff`, or `/escalation` resources on the live API. The mobile app implements those care-team workflows on top of alerts, threads, and local encrypted audit records:

- **Triage:** filter staff alerts by urgency, open/assigned/acknowledged.
- **Handoff:** structured checklist + sensitive thread note. Clinician departure reassignment remains `POST /admin/staff/{id}/deprovision` (admin).
- **Escalation:** confirmation + reason, queued acknowledgement with version check, local audit trail.

guidopress remains an optional companion. The app only reads clinician-approved pins through `GET /content/{slug}`.

## Encryption-key alignment

Server field encryption uses `STAFFMISSIVE_ENCRYPTION_KEYS` (Fernet, newest first) and `STAFFMISSIVE_FINGERPRINT_KEY`. Those keys **never** ship in the mobile app or in git.

Development backends without keys generate an **ephemeral** cipher and log a warning; data becomes unreadable after restart. The mobile app:

- never stores or displays server encryption keys
- warns when the session is synthetic, demo-identity, or otherwise a development backend
- keeps its **own** local cache key in Keychain/Keystore, distinct from server Fernet keys

## TLS, pinning, and transport

- Release builds require HTTPS. Cleartext HTTP is refused by Dart policy, Android `network_security_config.xml`, and iOS ATS.
- Debug builds may allow cleartext only to localhost / emulator loopback.
- Optional certificate pins: `--dart-define=STAFFMISSIVE_TLS_PINS=<base64 sha256,...>`.
- Platform TLS stacks negotiate TLS 1.3 where available; handshake failure is fail-closed.

## Offline sync and conflict state machine

Every mutation gets a client request id (`m-<uuid>`) sent as `Idempotency-Key` and `X-Client-Request-Id`. Assignment-style backend idempotency is used where the API supports it. Message replies are deduplicated in the synthetic backend and locally by request id; the live reply endpoint does not yet persist idempotency keys, so the client never retries a **synced** reply and surfaces conflicts instead of silently duplicating.

Outbox states: `queued` → `syncing` → `synced` | `conflict` | `failed`.

- Network / 5xx: exponential backoff, stay `queued`.
- 401: `failed`, user must sign in again.
- 409 or stale alert version token: `conflict`. The user must **Retry after review** or **Keep local, do not send**. Items are never silently dropped.

Optimistic concurrency: alerts expose `acknowledged_at`; the client stores `id:open` or `id:<timestamp>` as `expectedVersion` and re-reads before acknowledge. Assignment cancel/status uses the server 409. Org-config `expected_version` remains an admin API concern.

## AI

AI helpers are **off by default**, shown only when `GET /staff/ai/status` reports enabled **and** the user opts in under Settings. Summaries are read-only and advisory. Draft replies are never sent until the clinician queues a normal reply. If the backend AI switch is off, AI UI is hidden.

## Non-goals

This client does not replace the web UI, does not store server Fernet keys, and does not claim HIPAA compliance.
