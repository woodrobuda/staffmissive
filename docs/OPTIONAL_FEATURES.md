# Optional features (off until the org enables them)

Every route below answers `404 {"detail": "Feature not enabled"}` until the org's accepted configuration
turns the feature on (see `ORG_CONFIGURATION.md`). Turning a feature off again takes effect immediately,
including for break-glass grants that have already been issued.

| Feature flag | Routes | Behavior |
|---|---|---|
| `break_glass` (needs `privacy_officer_id`) | `POST /break-glass`, `GET /break-glass/{id}/results`, `GET /break-glass/{id}/threads`, `GET /privacy/break-glass`, `POST /privacy/break-glass/{id}/review` | Clinicians/nurses only. A specific reason (≥ 20 chars, encrypted) is required. Access is read-only, time-limited (`break_glass_max_minutes`, default 60), and every grant and read is audited. The privacy officer gets a high-priority alert and a review queue, and cannot review their own access. |
| `patient_attachments` | `POST /messages/threads/{id}/attachments`, `GET .../attachments/{aid}` | Patients only. PNG/JPEG detected by magic bytes. Text, EXIF, time and APPn/COM metadata are stripped, then the file goes through the malware-scan hook (`create_app(malware_scanner=...)`). Uploads are **refused (503) if no scanner is configured**. Size limit `attachment_max_bytes`; deployments must also raise `STAFFMISSIVE_MAX_BODY_BYTES`. Files are encrypted at rest, labeled "Patient-submitted. Not reviewed by your care team." until staff open them, and marked `ai_analysis: never`. PDF is refused until a vetted PDF sanitizer is added. |
| `feedback_channel` (needs `patient_experience_contact_id`) | `POST /patient/feedback`, `GET /feedback` | Separate from clinical messages and routed to the patient-experience contact. A fixed keyword rule list flags possible harm (high-priority alert). Not monitored for emergencies (the patient is told this). |
| `research_export` (needs `privacy_officer_id`) | `GET /admin/research-export`, `POST /patient/research-opt-out` | Privacy officer only. Safe Harbor style: no direct identifiers, random subject codes per export, dates reduced to year. Opted-out patients are excluded. Every export is audited. (Opt-out is always available.) |
| `home_readings` | `POST /patient/readings`, `GET /provider/patients/{id}/readings` | Send only. No thresholds, alerts on values, or interpretation. Labeled "patient-reported, not reviewed" until a clinician opens them; the sweep alerts the care team when readings stay unreviewed past `unreviewed_alert_hours`. |
| `care_plan_reminders` | `POST /provider/patients/{id}/care-plan-reminders` | Fixed, PHI-free templates only. Refused for discharged/deceased patients. |
| `video_visits` (needs `video_visit_url`) | `GET /patient/video-visit` | Returns the org's existing video-service link. |
| `appointments_mode` | `GET /patient/appointments`, `POST /patient/appointment-requests`, `GET/POST /front-desk/appointment-requests[...]` | `none` (default), `callback` (patient request → front-desk queue), or `scheduling_link`. Nothing is ever booked automatically. |
| `ai_staff_assist` (also needs `STAFFMISSIVE_AI_ENABLED=true`) | `POST /staff/ai/threads/{id}/reply-suggestion`, `POST /staff/ai/threads/{id}/summary` | Staff-side only. AI-labelled suggestions/summaries for the thread's clinician; never sent, never books or joins anything; sensitive messages excluded by default; patient opt-out honored; audited. See `AI.md`. |
| `condition_pathway` | see `PATHWAY.md` | Synthetic diabetes-v1 demonstration. Rule flags are for review only. Python reference only, pending Rust. |
| `social_needs_screening`, `machine_translation`, `patient_trend_view` | none yet | Flags exist so orgs can record intent; the features are not built (see ROADMAP). |

## Always-on (not optional)
- **Pre-send warnings** (`POST /messages/threads/{id}/presend-check`, plus `warnings` on staff sends): rule
  based, advisory, never block. Rules: another patient's identifier in the text; sensitive-topic terms in a
  message not labeled `sensitive`. staffmissive stores no patient names, so name matching is not possible.
- **Assigned content reading behavior** (`POST /provider/patients/{id}/content-assignments`,
  `POST /patient/content-assignments/{id}/reading`, `GET /provider/patients/{id}/content-assignments`):
  records only opened/not opened, open count, maximum scroll depth and time open. Labeled "Observed reading
  behavior only. Does not indicate understanding." There is no teach-back or comprehension inference.
