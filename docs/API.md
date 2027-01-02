# API

Auth: `Authorization: Bearer <OIDC access token>` (dev/test only: `X-Demo-User: <person id>`).
Errors: `{"detail": "..."}`; validation errors `{"detail":"Validation failed","errors":[{"loc","type"}]}`.
Denied object access returns **404**. Roles: `provider` (clinician), `nurse`, `front_desk`, `admin`, `patient`; see `ORG_CONFIGURATION.md`. Tokens with an `act` claim (automated actors) get 403 on every send endpoint. Text fields in responses are **HTML-escaped**. Times are ISO-8601 UTC.

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/health` | none | liveness |
| GET | `/ready` | none | DB check |
| GET | `/provider/patients` | clinician/nurse | patients with active relationship in caller's org (audited `patients.list`) |
| POST | `/surveys/{instrument_id}/assignments` | provider | `{patient_id, idempotency_key (8–120, [A-Za-z0-9._:-]), due_at?}` → `AssignmentOut`; replay → `idempotent_replay:true`; key reuse w/ different body → 409 |
| POST | `/provider/assignments/{id}/cancel` | provider (owner) | `assigned → cancelled`, else 409 |
| GET | `/provider/assignments/{id}/result` | clinician/nurse (owner, active rel.) | `{review_status, reviewed_by, assignment_id, patient_id, instrument_version, score, answers_fingerprint, submitted_at, notice}` |
| GET | `/patient/assignments?limit&offset` | patient | own assignments |
| GET | `/patient/assignments/{id}` | patient (owner, active rel.) | includes pinned `questions` (audited `assignment.read`) |
| POST | `/assignments/{id}/responses` | patient (owner, active rel.) | `{answers: {key: int}}`; replay same answers → original; different → 409; cancelled/completed/past due → 409 |
| POST | `/messages/threads` | provider | `{patient_id, subject ≤200, body ≤4000}` |
| GET | `/messages/threads` | clinician/nurse/patient | threads where caller participates and relationship is active (audited `threads.list`) |
| GET | `/messages/threads/{id}/messages` | participant | decrypted, escaped bodies; redacted → `null` |
| POST | `/messages/threads/{id}/messages` | participant | `{body ≤4000, sensitive?}`; staff sends also return advisory `warnings` |
| POST | `/admin/care-relationships` | admin | `{provider_id, patient_id}` same org |
| POST | `/admin/care-relationships/{id}/end` | admin | revokes access |
| POST | `/admin/instruments/{id}/versions` | admin | `{title, questions: {key: {min, max}}}` → new immutable version |
| GET | `/admin/audit/verify` | admin | `{valid, checked, first_bad_id}` |
| POST | `/admin/content-pins` | admin | `{slug, revision}` → fetch from guidopress, create a proposal (`pending_clinician_approval`) |
| GET | `/content-pins/proposals` | clinician or admin | pending proposals with the currently approved revision |
| POST | `/content-pins/proposals/{id}/approve` | clinician (not proposer) | makes the version visible to patients |
| POST | `/content-pins/proposals/{id}/reject` | clinician (not proposer) | |
| POST | `/admin/content-recalls/sync` | admin | apply guidopress safety recalls: hide, close proposals, alert care team |
| POST | `/assignments/{id}/progress` | patient (owner) | `{answers: partial, last_item?}`; returns `crisis` on PHQ-9 self-harm item > 0 |
| GET | `/provider/patients/{id}/trends/{instrument_id}` | clinician/nurse (active rel.) | bands, MID, points, "not a diagnosis" |
| GET | `/staff/alerts?include_acknowledged` | staff | own alerts (self-harm, incomplete survey, unreviewed data) |
| POST | `/staff/alerts/{id}/acknowledge` | recipient | |
| GET | `/patient/notices` | patient | generic notices (care-team change) |
| POST | `/admin/patients/{id}/care-status` | admin | `{status: active|discharged|deceased}` |
| POST | `/admin/staff/{id}/deprovision` | admin | `{successor_id}` required for clinicians/nurses |
| — | optional feature routes | see `OPTIONAL_FEATURES.md` | all 404 until enabled by org config |
| GET | `/safety/minimums` | any | locked safety minimums + emergency notice text |
| GET | `/admin/org-config` | admin | effective settings (strict defaults until accepted) |
| GET | `/admin/org-config/history` | admin | accepted versions (who, when, sha256) |
| POST | `/admin/org-config` | admin | `{settings, accepted_by_name, accepted_by_title, attestation: true, expected_version?}` → new version; locked minimums → 422 |
| GET | `/content/{slug}` | any org member | clinician-approved, non-recalled pinned snapshot `{slug, revision, title, body, sha256, source}` |
| GET | `/provider/patients/{id}/observations` | clinician/nurse | pathway feature; synthetic observations; care relationship required |
| GET | `/provider/condition-flags`, `/{id}` | clinician/nurse | proposed flags for review; synthetic demonstration label |
| POST | `/provider/condition-flags/{id}/confirm`, `/dismiss` | clinician/nurse | `{reason}`; 404 without a care relationship |
| POST | `/provider/condition-flags/{id}/release` | clinician/nurse | clinician-written message; assigns approved education |
| GET | `/patient/pathway/releases` | patient | released synthetic results and education ids |
| POST | `/patient/pathway/releases/{id}/viewed` | patient | records results viewed; first view alerts the care team |
| POST | `/dev/pathway/simulate` | staff | development/test only synthetic lab simulator |

Example:
```bash
curl -X POST localhost:8000/surveys/wellbeing-demo/assignments -H 'X-Demo-User: provider-1' \
  -H 'content-type: application/json' -d '{"patient_id":"patient-1","idempotency_key":"assign-0001"}'
```
OpenAPI is served at `/docs` and `/openapi.json` outside production.

## AI staff assistance (off by default; see AI.md)

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/staff/ai/status` | any staff | `{ai_features, deployment_enabled, org_enabled, provider, model, endpoint_is_local, staff_side_only, include_sensitive_messages, patient_default, label, never}` |
| POST | `/staff/ai/threads/{id}/reply-suggestion` | clinician/nurse (`ai.assist`, thread participant) | `{instruction?}` → `{suggestion, withheld_reason, label, ai_generated, status:"draft", sent:false, ...}`; 404 feature off/no access, 403 role/delegated/patient opted out, 409 nothing visible, 502 model error |
| POST | `/staff/ai/threads/{id}/summary` | same | `{summary, label, ai_generated, patient_visible:false, ...}` |
| POST | `/patient/ai-preference` | patient | `{allowed: bool}` |
