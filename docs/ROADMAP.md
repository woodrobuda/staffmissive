# Roadmap

- **guidopress:** recall feed is consumed (`content.py`). Still to do: ask guidopress for `GET /api/public/content/{slug}/revisions/{n}` so historical revisions can be
  pinned; optionally signed responses (guidopress signs `slug|revision|sha256`).
- Shared rate-limit store (Redis) or gateway-enforced limits for multi-instance deployments.
- External anchoring of audit head hash (e.g. object storage with object lock).
- Envelope encryption via KMS (per-org data keys) instead of static Fernet keys.
- Admin provisioning API / SCIM for `people` with IdP group mapping.
- Patient-initiated threads, read receipts.
- Attachments: PDF support behind a vetted sanitizer; production malware-scan adapter.
- Formal proxy/caregiver access, care-team (multi-participant) threads, and sensitivity-label/teen-proxy visibility rules.
- Social-needs screening instruments and 211 pointers; machine translation of messages (label + keep original).
- Notification delivery for queued reminders and staff alerts (content-free).
- Condition pathway: live identity service, FHIR ingest, full pathway tracking, web UI pages, Rust port, and a live second patient channel. The first Python slice is in `PATHWAY.md`.
- Retention for responses and legal holds; per-org retention policies.
- Load and fuzz testing (schemathesis), Postgres-backed CI job, container image scanning (Trivy) and SBOM.
- OpenTelemetry tracing with PHI-safe attribute allowlist.
