# Developer specification: staffmissive Rust port

Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.

> **SYNTHETIC DATA ONLY.** Research and non-clinical use. Not a medical device. Not validated for clinical use. Never hold real patient data (PHI). Demo scores are fictional arithmetic. Nothing here is a HIPAA compliance claim.

## Purpose

This document specifies the Rust port under `rust/`. The Python package `staffmissive/` remains the frozen reference implementation. The port reproduces the reference workflows on synthetic fixtures and is checked by `staffmissive-parity --check`.

## Layout

| Path | Role |
|---|---|
| `rust/` | Rust crate `staffmissive` |
| `rust/src/` | Domain, HTTP, crypto, audit, optional AI |
| `rust/fixtures/` | Synthetic fixtures and golden outputs captured from Python |
| `rust/parity/capture_golden.py` | Captures golden JSON from the frozen Python reference |
| `staffmissive/` | Frozen Python product (do not modify) |

## Runtime

- HTTP API on `STAFFMISSIVE_BIND` (default `127.0.0.1:8000`)
- SQLite for development and tests; production configuration still refuses SQLite
- Demo identity (`X-Demo-User`) only in development/test
- Field encryption is Fernet-compatible; answer fingerprints are HMAC-SHA256
- Audit events are hash-chained and append-only

## Functional surface

The port implements the core collaboration workflows:

- organization-scoped demo identity and role capabilities
- care-relationship gated patient lists, surveys, results, and trends
- assignment idempotency, progress save, submission, and clinician result review
- encrypted message threads with HTML-escaped output
- admin care relationships, instrument versions, org config, audit verify
- safety alerts for self-harm item answers (crisis resources 988/911)
- optional AI status (off by default)

Survey instruments store item keys (`q1`…) and numeric ranges only. Item wording is supplied by the organization and is not present in core code or fixtures.

## AI layer

Compiled only with `--features ai`. Completely disabled unless `REPO_AI_ENABLED=1`. `REPO_AI_DISABLED=1` always wins.

When enabled, the layer is advisory and read-only:

- MCP-style read tools for workflow state the caller's organization and role allow (statuses, dates, counts)
- optional local web chat UI
- thread summary for staff (what happened, what is open, who is waiting)
- draft reply for staff approval (staff edits and sends; AI never sends)
- unanswered / overdue overview
- survey and assignment status summary (counts and statuses only)

Message bodies stay encrypted at rest. A model sees decrypted text only inside the caller's authorized view, after redaction. Tests and CI use a mock backend and make zero outbound network calls. AI never sends messages or mutates clinical state.

## Parity

```bash
python3 rust/parity/capture_golden.py
cd rust && cargo run --all-features --bin staffmissive-parity -- --check
```

`--check` must print `0 gap / 0 fail`.

## Checks

```bash
cd rust
cargo fmt --check
cargo clippy --all-targets --all-features -- -D warnings
cargo test --all-features
cargo run --all-features --bin staffmissive-parity -- --check
cargo audit --deny warnings
cargo deny check
```
