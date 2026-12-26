# Safety flows

## Emergency notice (always on)
Every response under `/messages`, `/patient` and `/assignments` carries an `X-Emergency-Notice` header, and
thread/message write responses include `emergency_notice`. The text tells patients to call 911 or 988 and
that messages are not monitored for emergencies. There is **no** automated urgent-language detection, and no
setting can remove the notice.

## Validated surveys (PHQ-9, GAD-7)
- Instruments may declare a `scoring` profile (`phq9`, `gad7`). The admin endpoint enforces the item
  structure (item keys and 0–3 ranges). Item wording is supplied by the org; the seed only has the structure.
- Patients can save partial answers (`POST /assignments/{id}/progress`); partials are encrypted at rest.
- **Self-harm item:** if the PHQ-9 self-harm item is answered above "not at all", on a partial save or a final
  submit, the response includes 988/911 crisis resources, an urgent `self_harm_item` staff alert goes to the
  org's `safety_contact_id` (fallback: the assigning clinician), and an audit event is written. One alert
  per assignment.
- Patients are not shown an interpretation of validated scores.
- **Incomplete surveys:** the sweep (`python -m staffmissive.jobs`) flags past-due, unfinished assignments
  neutrally ("Started, not completed" or "Not started", answered items, stop point; no inferred reason).
  When the consecutive count reaches the org threshold (default 2), it raises a higher-priority outreach flag.
- **One reminder:** at most one PHI-free reminder per assignment, queued within 24 h of the due time.
- **Clinician trend view:** `GET /provider/patients/{id}/trends/{instrument_id}` returns scores over time,
  published severity bands, change from previous, whether the change meets the minimal important difference,
  and the label "Not a diagnosis".

## Patient-reported data
Survey results show `review_status: "patient-reported, not reviewed"` until a clinician first opens them.
The sweep alerts the responsible clinician when a result stays unreviewed past the org's
`unreviewed_alert_hours` (default 72). No response time is promised to patients.

## Discharge and death
`POST /admin/patients/{id}/care-status` (`active` | `discharged` | `deceased`). A non-active status
immediately cancels open survey assignments and queued reminders, stops new assignments and reminders, and
blocks outbound staff messages (`409`, audited as `message.outbound_blocked`). Records are kept. `deceased`
cannot be reverted.

## Clinician departure (locked minimum)
`POST /admin/staff/{id}/deprovision` is the only way to remove a staff member's access. For a clinician or
nurse it **requires** `successor_id`, a different active clinician or nurse in the same org. In one
transaction it moves care relationships, threads, open assignments, assignments with unreviewed results, and
unacknowledged alerts to the successor; adds a generic care-team-change notice for each affected patient
(`GET /patient/notices`); audits each reassignment; and only then deactivates the account.

## Patient content: clinician approval and recalls
- `POST /admin/content-pins` no longer publishes to patients. It fetches the guidopress revision and creates a
  **proposal**. A clinician (`content.approve`; not the proposer) approves or rejects it at
  `POST /content-pins/proposals/{id}/approve|reject`. Approval is audited with the approver's role. Until a new
  version is approved, patients keep the previously approved version. Pins that existed before this change
  have no clinician approval and stay hidden until a clinician approves them.
- `POST /admin/content-recalls/sync` (and the same function from a scheduler) reads guidopress's public recall
  feed. A recalled revision is hidden from patients immediately, pending proposals for it are closed, and a
  high-priority alert goes to the clinicians who assigned it and the org's clinical safety reviewer (or, if
  neither exists, to all clinicians in the org).
- The sweep alerts the clinical safety reviewer when an approved pin is older than the org's
  `content_review_months` (default 12).
