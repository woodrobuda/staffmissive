# staffmissive mobile threat model

Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.

Scope: the iOS/Android care-team client in `mobile/`, its local storage, and its TLS session to the staffmissive API. **Engineering threat model, not a HIPAA assessment.** Synthetic data only.

Assets: OIDC access tokens, local DB encryption key, PIN verifier, cached threads/alerts, outbox payloads, TLS pins.

Trust boundaries: device user ↔ app, app ↔ OS Keychain/Keystore, app ↔ staffmissive API, app ↔ OS backup/screenshot services, shared clinical-floor devices.

## STRIDE

| Threat | Example | Mitigations | Residual |
|---|---|---|---|
| **S**poofing | Stolen unlocked phone; demo header in production | OIDC bearer tokens; demo identity compile-time off in release; PIN/biometric lock; idle timeout; lock on background | IdP compromise; shoulder surfing of PIN |
| **T**ampering | Edit offline outbox; MITM | AES-256-GCM local store; TLS; optional cert pins; server authz unchanged | Device malware with OS privileges |
| **R**epudiation | Clinician denies acknowledgement | Server audit chain unchanged; local handoff/escalation trail with client request ids | Local trail is device-scoped until synced |
| **I**nformation disclosure | Screenshot, backup, logs, recents | Android `FLAG_SECURE`; `allowBackup=false`; data extraction rules; iOS privacy cover; `NSURLIsExcludedFromBackupKey`; redacting logger | OS accessibility services; compromised device |
| **D**enial of service | Offline queue flood | Bounded message size; backoff; user-visible failed/conflict states | Device storage exhaustion |
| **E**levation of privilege | Patient token in staff app; role UI bypass | `/me` role gate; server remains source of truth; 404 on denied objects | Stolen clinician token until expiry |

## Care-team device risks

Shared floor devices are the primary residual risk. Mitigations: short idle timeout (default 5 minutes), automatic lock on background, privacy overlay, FLAG_SECURE, no cloud backup of local cache.

## Control mapping

| Control | Implementation |
|---|---|
| TLS 1.3 / HTTPS | Release refuses HTTP; ATS; network security config |
| SPKI/cert pinning | Optional `--dart-define=STAFFMISSIVE_TLS_PINS` |
| Keychain / Keystore | `flutter_secure_storage` with `first_unlock_this_device` and AES-GCM Keystore wrapping |
| Encrypted local store | AES-256-GCM; key only in secret store |
| Screenshot / backup | FLAG_SECURE, allowBackup false, iOS backup exclusion + privacy cover |
| Logging hygiene | Allowlisted fields; tokens, ids, bodies redacted |
| Input validation | Same id/text limits as staffmissive schemas; control/bidi strip |
| Ephemeral server keys | Warning banner; keys never embedded |

## Residual risks

- Live message reply API does not persist `Idempotency-Key`; the client avoids retrying synced replies and shows conflicts.
- Certificate pinning is optional until operators configure pins.
- Jailbroken/rooted devices can defeat Keychain/Keystore.
- This app is not validated for clinical use.
