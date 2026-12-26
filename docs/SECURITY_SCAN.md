# Security scan notes: Rust port

Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.

> **SYNTHETIC DATA ONLY.** Research and non-clinical use. Not a medical device. Not validated for clinical use. Never hold real patient data (PHI).

## Scope

This note covers the Rust port under `rust/` and the CI jobs added for it. Existing Python security workflows (gitleaks, semgrep, osv-scanner, trivy, bandit, pip-audit) remain in place.

## Controls carried into the port

- Demo identity refused outside development/test
- Authorization failures return 404 for object access (no existence oracle)
- Message subjects/bodies and survey answers encrypted at rest
- Outputs HTML-escaped; control and bidi characters stripped
- Hash-chained audit log
- AI off by default; `REPO_AI_DISABLED=1` always wins
- AI never sends messages or mutates state
- Tests/CI use a mock model and make zero outbound network calls
- Survey fixtures contain keys and ranges only, never instrument item text

## Dependency checks

Run from `rust/`:

```bash
cargo audit --deny warnings
cargo deny check
```

`rusqlite` is pinned to a release that bundles SQLite with the CVE-2026-119375 fix. The private crate has no license field because this repository grants no license; `cargo deny` ignores the unpublished private crate and still checks third-party licenses.

## Residual notes

- Golden parity normalizes timestamps and fingerprints; ciphertext bytes are not compared.
- Hosted model endpoints, when an operator later enables AI, require the same operational controls as the Python reference (local endpoint by default; no keys in the repository).
