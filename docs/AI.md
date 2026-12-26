# AI staff assistance (optional, OFF by default, staff-side only)

> **staffmissive is AI-enabled software, but AI is OFF unless BOTH the operator and the organization turn it on.**
> AI is **staff-side only**: patients never talk to an AI. Every AI output is labelled
> **"AI-drafted — review before sending"** (reply suggestions) or
> **"AI-generated summary — for care team only; verify against the thread"** and is never sent automatically.

## What it does
| Endpoint | Who | Result |
|---|---|---|
| `GET /staff/ai/status` | any staff role | `ai_features` enabled/disabled, deployment vs org switch, provider, model, local/hosted, label, and the `never` list |
| `GET /admin/org-config` | settings managers | now includes an `ai_features` block (same content) next to the org settings, so the admin screen shows whether AI is on |
| `POST /staff/ai/threads/{id}/reply-suggestion` `{"instruction": "..."}` | clinician/nurse with `ai.assist` who can read the thread | A **suggested reply** (`status: "draft"`, `sent: false`). The clinician edits it and sends it with the normal reply endpoint, where the rule-based pre-send warnings run as usual |
| `POST /staff/ai/threads/{id}/summary` | same | A short care-team summary (`patient_visible: false`) |
| `POST /patient/ai-preference` `{"allowed": bool}` | the patient | The patient's choice whether staff may use AI on their messages (a consent setting; no AI is shown to patients) |

## What it never does (existing decisions unchanged)
- **Never sends a message**: it only returns text to the clinician; no message rows are created. Delegated
  (automated, `act`-claim) tokens cannot use AI endpoints at all, and still cannot send.
- **Never books appointments and never joins video visits**: the AI code has no access to appointment, video,
  reminder or content-assignment code paths (enforced by structural tests).
- **Never infers patient understanding**; reading-behavior labels are untouched.
- **Pre-send warnings stay rule-based**: `presend.py` is unchanged and does not import AI code (tested).
- **Staff can always override**: suggestions are optional, editable, and ignorable.
- **Never drafts dosing instructions** (locked minimum `no_ai_drafted_dosing`): the prompt forbids it and a
  rule-based check withholds any suggestion that looks like dosing (`withheld_reason: possible_dosing_instructions`).
- **Never reads attachments** (`ai_analysis: never` still holds).

## Least privilege, visibility and audit
- New capability `ai.assist`, granted to `provider` and `nurse` only; orgs can remove it via `role_restrictions`.
  `front_desk`, `admin` and patients get 403.
- The AI sees **only the messages the requesting staff member can already read**: the same participant +
  active-care-relationship check as `GET /messages/threads/{id}/messages` (404 otherwise, audited as denied).
- **Sensitivity labels**: messages labelled `sensitive` are **excluded** from AI input unless the org sets
  `ai_include_sensitive_messages: true`. Redacted messages are never included. Responses report
  `sensitive_messages_excluded`.
- **Patient choice**: with the default `patient_ai_opt_out_default: true`, AI is not used on a patient's thread
  until the patient opts in (`POST /patient/ai-preference`) or the org changes the default. A patient's explicit
  choice always wins.
- **Audit**: every use writes an audit event: `ai.reply_suggestion` / `ai.thread_summary` with outcome `success`,
  `withheld_possible_dosing_instructions`, `withheld_empty` or `patient_opted_out`; patient choices write
  `ai.patient_preference.true|false`. Message text and model output are never logged.

## How to enable
1. Operator: run a local model (e.g. `ollama serve`, `ollama pull llama3.1`) and set:
   ```
   STAFFMISSIVE_AI_ENABLED=true
   STAFFMISSIVE_AI_PROVIDER=local
   STAFFMISSIVE_AI_BASE_URL=http://127.0.0.1:11434/v1
   STAFFMISSIVE_AI_MODEL=llama3.1
   ```
   On startup the log prints `ai_features=ENABLED staff_side_only provider=... endpoint=local` (or
   `ai_features=disabled ...`), and the OpenAPI description shows **AI features: ENABLED (staff-side only)**.
2. Organization: an org officer accepts a configuration with `"features": {"ai_staff_assist": true}` via
   `POST /admin/org-config` (versioned, attributed and audited like every other feature).
3. Optionally: `patient_ai_opt_out_default` and `ai_include_sensitive_messages` (both strict by default).

A model on your own network (e.g. `http://ollama:11434/v1`) needs `STAFFMISSIVE_AI_ENDPOINT_ON_PREMISES=true`.

## Hosted providers — BAA required
> ⚠️ **Thread messages are PHI. Never send them to a hosted model provider without a signed HIPAA Business
> Associate Agreement (BAA)** with that provider, plus zero-retention / no-training terms.

The app refuses to start with a non-local AI endpoint unless `STAFFMISSIVE_AI_HOSTED_BAA_CONFIRMED=true`.

| `STAFFMISSIVE_AI_PROVIDER` | Endpoint | Key |
|---|---|---|
| `local` (default) | `STAFFMISSIVE_AI_BASE_URL` (default `http://127.0.0.1:11434/v1`) | none |
| `openai-compatible` | `STAFFMISSIVE_AI_BASE_URL` | env var named by `STAFFMISSIVE_AI_API_KEY_ENV` |
| `openai` | `https://api.openai.com/v1` (or set `STAFFMISSIVE_AI_BASE_URL`, e.g. Azure OpenAI) | same |
| `anthropic` | `https://api.anthropic.com/v1` | same |
| `fake` | deterministic stub; development/test only | none |

`STAFFMISSIVE_AI_API_KEY_ENV` holds the **name** of the variable containing the key; keys are never stored in code
or config files. `STAFFMISSIVE_AI_TIMEOUT_SECONDS` defaults to 60.

## Data handling
- Sent to the model: up to the last 50 visible, non-redacted (and, by default, non-sensitive) message bodies of
  that one thread, tagged only as `patient` or `staff`, plus the clinician's optional instruction. No names, ids,
  attachments, survey answers, readings or other threads.
- Model output is cleaned and HTML-escaped like any other text and is not stored.
- With a local endpoint nothing leaves your infrastructure. staffmissive remains synthetic-data-only (see README).

## Tests
`tests/test_ai_staff_assist.py`: deterministic fake provider and mocked HTTP. Live test only with `STAFFMISSIVE_AI_LIVE_TEST=1`.

## Relationship to the read-only AI access layer

Staff-side assistance (this document) is separate from the optional read-only MCP server and web chat described in [AI_ACCESS.md](AI_ACCESS.md). That layer is gated by `REPO_AI_ENABLED` / `REPO_AI_DISABLED`. This feature is gated by `STAFFMISSIVE_AI_ENABLED` and the org feature `ai_staff_assist`. Both are off by default. Implementation lives in `staffmissive/staff_assist.py` and `staffmissive/staff_ai_routes.py`, alongside (not instead of) the existing `staffmissive.ai` package.
