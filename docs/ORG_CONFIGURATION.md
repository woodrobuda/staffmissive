# Organization configuration and safety minimums

Each organization runs with the **strictest defaults** until a named org officer accepts a configuration.
Every optional feature is **off** until that org enables it. Configuration is stored as immutable,
numbered versions (`org_configurations`): the full settings JSON, its SHA-256, the accepting staff member's
id, their typed name and title, and the time. Every acceptance writes an `org_config.accept` audit event.

## Locked safety minimums (not configurable)

These are enforced in code. They are not settings, and a configuration payload that mentions them (or common
aliases) is rejected with `422`.

| Id | What the code guarantees |
|---|---|
| `crisis_handoff` | 911/988 guidance is always available to patients (see the emergency notice) and is returned on self-harm survey answers. |
| `ai_self_identification` | Automated participants must identify as automated. No automated participant exists in staffmissive today. |
| `clinician_approval_before_publishing` | Patient-facing content needs clinician approval before patients see it. |
| `audit_logging` | Patient-data reads and every configuration change are audit logged. |
| `no_ai_drafted_dosing` | Delegated (automated) tokens, identified by an RFC 8693 `act` claim, can never create threads or send messages. |
| `clinician_departure_reassignment` | A departing clinician's open work is reassigned to a named colleague before their access is removed. |
| `clinician_confirms_condition` | No automated principal can create a confirmed condition flag or move one to confirmed. |
| `no_automatic_disclosure` | Pathway results and education are released only by an authenticated clinician action. |
| `engagement_not_understanding` | Opening released material is observed access only and does not indicate understanding. |

`GET /safety/minimums` returns the list and the emergency notice text to any signed-in user.

## Settings (defaults in bold)

- `features.*`: `break_glass`, `patient_attachments`, `feedback_channel`, `research_export`,
  `social_needs_screening`, `care_plan_reminders`, `video_visits`, `machine_translation`, `home_readings`,
  `patient_trend_view`, `ai_staff_assist` (see `AI.md`), `condition_pathway` (see `PATHWAY.md`). All **false**.
- `appointments_mode`: **`none`** | `callback` | `scheduling_link` (needs `scheduling_url`, https). Nothing is
  ever booked automatically.
- Named contacts (must be active staff in the org): `safety_contact_id`, `privacy_officer_id` (required for
  break-glass), `patient_experience_contact_id` (required for feedback), `clinical_safety_reviewer_id`.
- Tunables: `break_glass_max_minutes` (**60**), `attachment_max_bytes` (**5 MiB**), `unreviewed_alert_hours`
  (**72**), `incomplete_survey_flag_threshold` (**2**), `content_review_months` (**12**),
  `record_retention_years` (**6**, minimum 6), `teen_proxy_visibility` (**strict**), `ai_disclosure_labels`
  (**true**), `patient_ai_opt_out_default` (**true**), `ai_include_sensitive_messages` (**false**).
- `role_restrictions`: per staff role, a list of capabilities to **remove**. Orgs can narrow roles, never widen them.

## Staff roles (least privilege)

| Role | Capabilities |
|---|---|
| `provider` (clinician) | patients.list, results.read, surveys.assign, messages.read, messages.send, threads.create, ai.assist |
| `nurse` (nurse / care coordinator; physician assistant maps here for now) | patients.list, results.read, messages.read, messages.send, threads.create, ai.assist |
| `front_desk` | appointments.manage, contacts.read (no clinical content) |
| `admin` | settings.manage, audit.verify, care.manage, content.pin, instruments.manage (no patient content) |

Clinical staff still need an active care relationship for any patient-scoped access.
