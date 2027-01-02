# staffmissive (Rust port)

Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.

> **SYNTHETIC DATA ONLY.** Research and non-clinical use. Not a medical device. Not validated for clinical use. Never hold real patient data (PHI). Demo scores are fictional arithmetic. Nothing here is a HIPAA compliance claim.

The Python tree (`staffmissive/`) is the reference implementation. Condition-pathway features are Python-only pending this port. This directory is the Rust port of the shared collaboration workflows.

## Build and test

```bash
cd rust
cargo fmt --check
cargo clippy --all-targets --all-features -- -D warnings
cargo test --all-features
cargo run --bin staffmissive-parity -- --check
```

AI is compiled only with `--features ai` and stays off unless `REPO_AI_ENABLED=1`. `REPO_AI_DISABLED=1` always wins.

See `docs/DEVELOPER_SPEC.md`, `docs/PARITY_REPORT.md`, and `docs/USER_MANUAL.md`.
