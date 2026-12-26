# Threat model

Scope: staffmissive API, its database, its dependencies on the OIDC IdP and guidopress. **This is an engineering
threat model, not a HIPAA compliance assessment.** The system must only hold synthetic data.

Assets: identity mapping (`people`), care relationships, survey answers, message content, audit log,
encryption/HMAC keys, pinned content.

Trust boundaries: client ↔ API (internet), API ↔ IdP (JWKS), API ↔ guidopress, API ↔ PostgreSQL, operators ↔ secrets.

## STRIDE

| Threat | Example | Mitigations | Residual |
|---|---|---|---|
| **S**poofing | Forged JWT; `alg:none`; HS256 with public key; demo headers in prod | JWKS signature check, pinned asymmetric algs, strict iss/aud/exp/nbf/iat, `kid` required; demo identity refused at startup in staging/prod; only `(iss,sub)` from token | IdP compromise; token theft (short TTL at IdP recommended) |
| **T**ampering | Edit audit rows; alter ciphertext; change instrument after assignment | Hash-chained audit + verify endpoint; Fernet authenticated encryption; immutable instrument versions; DB role without UPDATE/DELETE on audit (see hardening) | A DB superuser can rewrite the whole chain: anchor the head hash externally (roadmap) |
| **R**epudiation | Provider denies reading a result | `result.read`, `thread.read`, denials audited with actor id, chained | Clock is server-side only |
| **I**nformation disclosure | IDOR across orgs/patients; PHI in logs/errors; DB dump | Org+participant+active-relationship checks, 404 on denial; logs carry metadata only; validation errors don't echo input; field encryption; keyed HMAC fingerprints; `no-store` | Metadata (who talked to whom, scores) is not encrypted |
| **D**enial of service | Huge bodies, request floods, many answer keys | Body limit (64 KiB), per-IP rate limit, Pydantic length limits, pagination, JWKS refetch throttled | In-process limiter; use gateway/WAF in production |
| **E**levation of privilege | Role claim in token; patient → provider; admin of org A acting on org B | Roles from DB only; `org_id` claim must match; admin endpoints org-scoped; tests for each | Admin is powerful inside its org but has no patient-content capabilities; org config changes are versioned and audited |

## HIPAA-style considerations (informational)
- *Access control (§164.312(a))*: unique user ids via IdP; role + relationship-based access; automatic
  revocation on relationship end. Emergency (break-glass) access is built: reason required, time-limited,
  read-only, audited, privacy-officer review; off unless the org enables it.
- *Audit controls (§164.312(b))*: tamper-evident audit; every successful patient-linked read is logged,
  including patient lists, thread lists and single-assignment views.
- *Integrity (§164.312(c))*: authenticated encryption, hash chain, immutable versions.
- *Transmission security (§164.312(e))*: TLS terminated at a proxy (HSTS header set); https enforced for
  JWKS/guidopress in production.
- *Minimum necessary*: list endpoints return ids, not profiles; audit stores no free text.
- Not addressed here: BAAs, workforce training, risk analysis, backup/DR, breach notification — these are
  organizational controls outside a code repository.

## Configuration abuse
| Threat | Mitigation |
|---|---|
| An org (or compromised admin) disables a safety minimum | Minimums are code paths, not settings; payloads naming them are rejected; tests cover each |
| Silent config change | Immutable versions with accepting officer, sha256 and audit event; optimistic `expected_version` |
| Automated actor sends to a patient | `act`-claim tokens rejected on thread create and message send |

## Patient-safety failure modes
| Failure | Mitigation |
|---|---|
| Unapproved or recalled content reaches patients | Pins need clinician approval (no self-approval); recalls hide immediately and alert the care team |
| Self-harm answer goes unseen | Crisis resources returned immediately; urgent alert to a named contact with clinician fallback; audit event; one alert per assignment (no alert storms) |
| Departing clinician leaves orphaned threads/results | Deprovision requires a named successor and moves work in the same transaction before deactivation |
| Messages or prompts reach a discharged/deceased patient | Status change cancels prompts; outbound sends blocked and audited |
| Alerts leak PHI via notification channels | Alerts store structured ids only; reminders use a fixed PHI-free sentence |

## Optional-feature threats
| Threat | Mitigation |
|---|---|
| Break-glass used for curiosity | Reason required and encrypted; short expiry; every read audited; privacy-officer alert and review; no self-review |
| Malicious upload | Magic-byte type check, metadata stripping, mandatory scan hook (fail closed), size limit, encrypted storage, never sent to automated analysis |
| Re-identification from research export | Identifiers removed, per-export random codes, year-only dates, opt-outs honored, privacy-officer only, audited. Small-cell suppression is not implemented; review exports before release |
| Feedback used for urgent clinical issues | Patient told it is not monitored for emergencies; harm keywords raise a high-priority alert |
