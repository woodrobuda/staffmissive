# Condition pathway (diabetes-v1)

Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.

> **SYNTHETIC DATA ONLY.** Synthetic demonstration, not clinical decision support. Not a medical device. Never hold real patient data (PHI). Thresholds in the protocol file are placeholders for a walkthrough.

## Purpose

This is the first slice of a reusable condition pathway. A synthetic lab feed produces observations, a versioned protocol proposes flags for review, a clinician confirms or dismisses, and a confirmed flag can be released to the patient with approved education. Staffmissive is the patient channel for this slice.

The work is implemented in the Python reference (`staffmissive/`), which has PostgreSQL and OIDC. The Rust port is SQLite-only with stubbed OIDC and does not implement these pathway features yet.

## Role mapping

A physician assistant maps to the existing `nurse` role. No new role is added in this slice. In this slice a `provider` or `nurse` with an active care relationship may confirm or dismiss a proposed flag and release education.

## What this slice does

1. Load `staffmissive/protocols/diabetes-v1.yaml` and store an immutable protocol row with SHA-256.
2. Resolve synthetic lab subject ids through `staffmissive/identity_map.yaml`. That file is a placeholder for a later identity service.
3. Store encrypted observations.
4. Apply the protocol rule and propose `condition_flags` for review. Complication signals are separate flags.
5. Let a clinician confirm or dismiss with a reason.
6. Release a confirmed flag to the patient with a clinician-written message and clinician-approved education, using existing content assignments and reading telemetry.
7. Raise a first-open alert when the patient views results or opens education. If released material stays unopened past the protocol window, the sweep raises a worklist alert.
8. Keep existing care-relationship authorization, 404 on denial, and hash-chained audit events.

Every alert, flag, and API payload carries **Synthetic demonstration, not clinical decision support**. Engagement displays carry **Observed access only. Does not indicate understanding.** Alerts and notifications are content-free: identifiers and labels only.

## Language

New pathway features are Python-only, pending a later Rust port. Existing golden parity scenarios still cover the shared collaboration workflows.

## Enable the feature

The org feature `condition_pathway` defaults to off. Pathway routes return 404 until an admin accepts a configuration that turns it on.

```bash
python -m staffmissive.lab_simulator --patient lab-patient-1 --scenario elevated
```

Development and test only: `POST /dev/pathway/simulate`. The simulator refuses to run in staging or production.

## Walkthrough (API)

1. Admin enables `condition_pathway` and ensures care relationships for the provider and nurse.
2. Admin pins education such as `diabetes-basics`; a clinician approves the pin.
3. Simulator writes six months of synthetic HbA1c, fasting glucose, eGFR, and urine albumin/creatinine for `lab-patient-1`, mapped to `patient-1`.
4. The rule proposes a condition flag and any complication flags. The care team sees `condition_flag_review` alerts.
5. Provider or nurse confirms or dismisses with a reason.
6. After confirmation, the clinician releases results and required education.
7. Patient marks the release viewed and opens assigned content. First-open alerts appear on the staff worklist.
8. If the patient does not open released material within 14 days, `python -m staffmissive.jobs` raises `pathway_content_unopened`.

## External patient channel (disabled)

Staffmissive remains the patient channel. A small adapter interface can later send a released item to another patient channel. It is off by default. This slice never makes a live cross-service call. A stub records the JSON contract for tests.

Contract `patient-channel-release-1`:

- Auth: service credential in `Authorization` (documented; unused while the adapter is a stub)
- `idempotency_key`
- `correlation_id`
- `patient_ref` and `mapped_patient_ref` from the static synthetic ID map
- `kind`, `release_id`, `flag_id`
- content-free `notification` (`kind: content_free`, template `care_update`)
- `synthetic: true` and the synthetic demonstration label

`STAFFMISSIVE_EXTERNAL_PATIENT_CHANNEL` must stay false in production until a live adapter exists.

## Deferred

- Dedicated advanced-practice role
- Live identity service, quarantine, and merge tasks
- FHIR Observation ingest API and service principals
- Full pathway state machine, outbox, metrics, and worklist UI pages
- Live delivery to a second patient channel
- Rust implementation of these routes
- Visit booking and follow-up scheduling

## Safety

- Rules only propose flags for review. They never diagnose.
- Release is a clinician action.
- AI staff assist stays off by default and does not read observations, flags, or pathway releases.
- No PHI. Synthetic identifiers only.
