# Parity report: Python reference vs Rust port

Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.

> **SYNTHETIC DATA ONLY.** Research and non-clinical use. Not a medical device. Golden outputs were captured from the frozen Python reference on synthetic fixtures only. No real PHI. No survey instrument item text.

## Method

1. The Python application under `staffmissive/` was left unchanged.
2. `rust/parity/capture_golden.py` drove the Python `TestClient` with demo identities and synthetic people (`provider-1`, `patient-1`, …).
3. Golden responses were written to `rust/fixtures/golden/core.json`.
4. The Rust port replayed the same requests in-process.
5. `staffmissive-parity --check` compared status codes and bodies. Timestamps and answer fingerprints are normalized because Fernet IVs and wall-clock serialization differ; business fields (ids, scores, statuses, notices, crisis payloads, authorization denials) must match.

## Result

```
parity: 0 gap / 0 fail (28 scenarios)
```

Covered scenarios include health/ready, `/me`, patient lists, assignment and idempotent replay, progress, submission, clinician result, messaging, cross-provider 404, audit verify, safety minimums, org config, AI status (disabled), PHQ-9 crisis alert, trends, instruments, care relationships, and unauthorized thread creation.

## Gaps

None in the golden set. Optional org features that default to off are covered by Rust unit tests and the same 404 "Feature not enabled" contract as the reference.

## How to re-run

```bash
python3 rust/parity/capture_golden.py
cd rust && cargo run --all-features --bin staffmissive-parity -- --check
```
