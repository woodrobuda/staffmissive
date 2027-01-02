# Staffmissive user manual

Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.

> All names, record numbers, messages and other values in this manual and its screenshots are synthetic examples generated for demonstration. They do not describe real people.

This manual covers the Staffmissive web UI and the care-team mobile app in `mobile/`. The illustrated mobile manual is [mobile/docs/MOBILE_USER_MANUAL.md](../mobile/docs/MOBILE_USER_MANUAL.md) ([DOCX](../mobile/docs/MOBILE_USER_MANUAL.docx)). The API is described in [API.md](API.md) and safety behaviour in [SAFETY_FLOWS.md](SAFETY_FLOWS.md). A Rust port of the same workflows lives under `rust/` and is specified in [DEVELOPER_SPEC.md](DEVELOPER_SPEC.md).

## Contents

1. Getting started and sign-in
2. Navigation
3. Role-based use cases
4. Workflow use cases
5. Errors and troubleshooting
6. Security and privacy
7. AI kill switch
8. Glossary
9. Mobile care-team app
10. Condition pathway (synthetic demonstration)

## 1. Getting started and sign-in

Staffmissive's web UI is for care teams and patients: care relationships, encrypted message threads,
surveys (assignment, completion and results) and the staff worklist. It runs next to the Staffmissive API
and calls it in-process, so every relationship check, capability and audit event is the API's.

**Staffmissive is not for emergencies. Call 911, or call or text 988 in a mental health crisis.**

```bash
pip install -r requirements.txt -r requirements-ui.txt    # UI adds only Jinja2 (hash-pinned)
python -m staffmissive.ui                                    # http://127.0.0.1:8101 (this computer only)
```

1. Open the address your operator gives you (by default `http://127.0.0.1:8101`).
2. Paste the **access token** issued by your organisation's identity provider and choose **Sign in**.
3. Demo and test installations only: when the API allows the demo identity (never in production), the
   sign-in page also offers a **demo person id** (for example `provider-1` or `patient-1`).
4. The **Overview** shows what needs your attention for your role.
5. Choose **Sign out** when you finish. Sessions end after 15 minutes idle, after 8 hours, or when the API
   rejects your token.

![Figure: Sign-in page](images/ui/01-login.png)

## 2. Navigation

The top bar shows the product name, the pages your role can use, who you are signed in as, and **Sign out**. A yellow banner reminds you that the system holds synthetic data only. Pages adapt to narrow screens and follow your system's light or dark setting. Press Tab once on any page to reveal a **Skip to content** link.

| Menu item | What it shows | Who sees it |
|---|---|---|
| Overview | What needs attention for your role | Everyone |
| Worklist | Open safety alerts addressed to you (acknowledge) and, for providers, surveys you assigned (results, cancel) | provider, nurse, front desk, admin |
| My patients | Patients you have an active care relationship with; patient detail, survey assignment, trends, new conversation | provider, nurse (assigning: provider) |
| Messages | Your encrypted conversation threads | provider, nurse, patient |
| My surveys | Surveys assigned to you; answer, save progress, submit | patient |
| Notices | Notices about your care (for example a change in your care team) | patient |
| Care teams | Care relationships in your organisation; add or end them | admin |

![Figure: Provider overview](images/ui/02-provider-overview.png)

## 3. Role-based use cases

Roles are assigned outside the UI by an administrator. The UI enforces the same rules as the API on the server: hidden menu items are a convenience, not the protection.

| Action | provider | nurse | patient | front desk | admin |
|---|---|---|---|---|---|
| See own care-relationship patients | yes | yes | no | no | no |
| Assign / cancel survey | yes | no | no | no | no |
| Read survey results and trends | yes | yes | own answers | no | no |
| Messages | yes | yes | own threads | no | no |
| Acknowledge alerts addressed to you | yes | yes | no | yes | yes |
| Answer and submit surveys | no | no | yes | no | no |
| Manage care relationships | no | no | no | no | yes |

### Provider

**Can see**

- Only patients with an active care relationship to you (any other patient is "Not found")
- Those patients' survey trends and the results of surveys you assigned
- Your message threads and your safety alerts

**Can do**

- Assign a survey with an optional due date (submitting twice never creates a duplicate)
- Cancel an assignment (confirmation)
- Start a conversation and reply
- Acknowledge a safety alert (confirmation)

**Denied**

- Patients outside your care relationships, other providers' threads and assignments (404)
- Care-team administration (403)

![Figure: Another provider's patient is not found](images/ui/26-other-provider-not-found.png)

### Nurse

**Can see**

- Patients in your care relationships, their survey trends, your threads and alerts addressed to you

**Can do**

- Start conversations and reply; acknowledge alerts (confirmation)

**Denied**

- Assigning surveys (provider capability)
- Patients outside your care relationships (404)
- Care-team administration (403)

### Patient

**Can see**

- Your own surveys, threads with your care team and notices about your care

**Can do**

- Answer a survey, save progress, and submit it (confirmation)
- Reply in your threads

**Denied**

- Any staff page (worklist, patients, care teams: 403)
- Other patients' surveys and threads (404)

![Figure: Patient overview](images/ui/11-patient-overview.png)

### Front desk

**Can see**

- The overview and the worklist (alerts addressed to you)

**Can do**

- Appointment requests are handled through the API; they are not yet in the web UI

**Denied**

- Patients, results, messages and care teams (403)

![Figure: Front desk opening My patients is refused](images/ui/29-front-desk-patients-forbidden.png)

### Administrator

**Can see**

- Care relationships in your organisation (people are shown by id and role only)
- The worklist (alerts addressed to you)

**Can do**

- Add a care relationship between a staff member and a patient
- End a relationship (confirmation)

**Denied**

- Clinical content: patients' results and threads (403/404 unless also in a care relationship)

![Figure: Care teams](images/ui/24-admin-care-teams.png)

## 4. Workflow use cases

Each workflow below is an end-to-end example with synthetic data. Screenshots were taken from a local demo of this branch.

### Staff assign a survey and the patient responds

*Who:* a provider (provider-1) and a patient (patient-1)

1. **Provider.** Choose **My patients**, then the patient.

![Figure: My patients](images/ui/03-provider-patients.png)

2. Under **Assign a survey**, choose the survey (for example *PHQ-9*), optionally a due date (end of that day, UTC), and choose **Assign survey**. The survey appears under the patient's **My surveys**.

![Figure: Assign a survey](images/ui/05-provider-assign-survey.png)

![Figure: Survey assigned](images/ui/06-provider-survey-assigned.png)

3. **Patient.** Sign in and choose **My surveys**, then the survey.

![Figure: My surveys](images/ui/12-patient-surveys.png)

4. Answer the questions. **Save progress** keeps your answers so you can finish later.

![Figure: Answering a survey](images/ui/13-patient-answer-survey.png)

![Figure: Progress saved](images/ui/14-patient-save-progress.png)

5. When finished, tick the confirmation box and choose **Submit**. Answers cannot be changed after submitting.

![Figure: Submit with confirmation](images/ui/15-patient-submit-confirm.png)

![Figure: Survey submitted](images/ui/16-patient-submitted.png)

6. **Provider.** Open **Worklist** or the patient page and choose **View result**: score, severity band (for clinician reference, not a diagnosis) and answers. The patient page shows the trend with a *meaningful change* marker when the change reaches the instrument's minimal important difference.

![Figure: Survey result](images/ui/22-provider-result.png)

![Figure: Trend on the patient page](images/ui/23-provider-trend.png)

### Safety response and alert acknowledgement

*Who:* a patient and a provider

1. If a patient's answers indicate risk (for example on PHQ-9 item 9), the confirmation page immediately shows crisis resources (988 and 911) and says the care team has been notified.

![Figure: Crisis resources shown to the patient](images/ui/17-patient-phq9-crisis.png)

2. The provider's **Worklist** shows the open alert. After acting on it, tick the confirmation and choose **Acknowledge**; the acknowledgement is audited.

![Figure: Worklist with an open alert](images/ui/20-provider-worklist-alert.png)

![Figure: Alert acknowledged](images/ui/21-provider-alert-acknowledged.png)

### Messaging

*Who:* a provider and a patient

1. From the patient page, **Start a conversation** with a subject and message, or open **Messages**.

![Figure: Threads](images/ui/08-provider-messages.png)

2. Open a thread and reply. Before sending, the API checks the text and may show advisory warnings (for example when it mentions another patient); messages are encrypted at rest.

![Figure: Thread](images/ui/09-provider-thread.png)

![Figure: Reply sent](images/ui/10-provider-reply-sent.png)

3. The patient sees the same thread under **Messages**.

![Figure: Patient's view of the thread](images/ui/18-patient-messages.png)

### Administrator manages a care team

*Who:* an administrator

1. Choose **Care teams**. Active relationships are listed by staff id, role and patient id.
2. To add one, choose the staff member and patient and choose **Add relationship**. To end one, tick its confirmation and choose **End**. Ending a relationship removes the staff member's access to that patient immediately.

![Figure: Adding a care relationship](images/ui/25-admin-add-relationship.png)

### Dark mode

![Figure: Patient detail in dark mode](images/ui/04-provider-patient-detail-dark.png)

## 5. Errors and troubleshooting

| What you see | What it means and what to do |
|---|---|
| A patient or thread is "Not found" | You have no active care relationship with that patient, or the thread is not yours. Ask an administrator to add the relationship. |
| "This survey is no longer open" or similar (409) | It was already submitted, cancelled or expired. |
| A message shows a warning after sending | Advisory checks (for example a possible mention of another patient) are shown for your attention; the message was sent. |
| You are sent back to the sign-in page | Your session ended: 15 minutes without activity, 8 hours in total, sign-out, a server restart, or your token was revoked or your role changed. Sign in again. |
| "Your form expired or was not sent from this site" (403) | The page was open too long, you signed in again in another tab, or the form was submitted from another site. Reload the page and repeat the action. |
| "Tick the confirmation box" or "A reason is required" (400) | Consequential actions need the confirmation box ticked and, where shown, a written reason. Nothing was changed. |
| "Not permitted" (403) | Your role does not include this page or action. The navigation only shows what your role can use; ask an administrator if you need more access. |
| "Not found" (404) for a record you expected | The record does not exist or is outside what you are allowed to see. The UI deliberately does not say which, so record ids cannot be probed. |
| "Too many attempts" (429) on sign-in | More than 10 sign-in attempts from your address in a minute. Wait a minute and try again. |
| "Invalid Host header" (400) | The UI was opened under a host name it was not started with. Use the address your administrator gave you (default http://127.0.0.1:<port>). |
| "Something went wrong" (500) | An unexpected error. No details are shown or logged with record values; tell your administrator the time it happened. |

## 6. Security and privacy

* Sign-in sessions are held on the server. Your browser only keeps a random session cookie that scripts
  cannot read (`HttpOnly`, `SameSite=Strict`, and `Secure` when served over HTTPS).
* Every form carries an anti-forgery (CSRF) token, and cross-site submissions are refused.
* Pages run no JavaScript at all. A strict Content Security Policy blocks scripts, framing and remote
  content; all styling is served locally.
* Every value shown is escaped, so text typed into a record cannot run as code in someone else's browser.
* Every record you open is authorized on the server for your role (and, where relevant, your tenant,
  ownership or care relationship). Changing a number in the address bar does not reveal other records.
* Server logs record only the method, the page name and the status code: no record values, names,
  free text or credentials.
* By default the UI listens only on this computer (127.0.0.1). Wider access requires TLS and an explicit
  list of allowed host names.

## 7. AI kill switch

The web UI does not use AI. It never imports or calls the optional AI access layer, and it works the same whether AI access is enabled or disabled. The AI kill switch is unchanged: AI access is **off unless `REPO_AI_ENABLED=1`**, and **`REPO_AI_DISABLED=1` always turns it off**, even when a model URL, model name or API key is configured. With AI disabled, every page and workflow in this manual works exactly as described. See [AI_ACCESS.md](AI_ACCESS.md).

The Rust port follows the same rule. AI is compiled only with `--features ai` and stays off unless `REPO_AI_ENABLED=1`. When an operator later enables it, staff may request a thread summary (what happened, what is open, who is waiting), a draft reply for their own approval, an unanswered/overdue overview, and a survey/assignment status summary of counts and statuses. Staff edit and send any draft themselves. AI never sends messages or changes records. Patients never talk to the AI.

## 7a. Rust port (operators and developers)

```bash
cd rust
cargo run --bin staffmissive
cargo run --all-features --bin staffmissive-parity -- --check
```

Use the same synthetic demo identities as the Python reference (`provider-1`, `patient-1`, `admin-1`) in development/test only. Role and workflow use cases in sections 3 and 4 apply unchanged: providers assign surveys and message patients in their care relationships; patients answer surveys and reply; nurses read results and messages; front desk and admin stay within their capabilities; another provider's patient is not found.

## 8. Glossary

| Term | Meaning |
|---|---|
| Care relationship | An active link between a staff member and a patient; the basis for all access |
| Assignment | A survey assigned to a patient by a provider |
| Instrument | A survey definition such as PHQ-9 or GAD-7 |
| Severity band | The published score range for an instrument; shown for clinician reference only |
| Minimal important difference | The smallest score change considered meaningful for an instrument |
| Safety alert | A notification to the care team when answers indicate possible risk |
| Thread | An encrypted conversation between a patient and their care team |
| Capability | A permission derived from your role and your organisation's restrictions |

## 9. Mobile care-team app

The iOS and Android app in `mobile/` is for **staff roles** (`provider`, `nurse`, `front_desk`, `admin`). It is research / non-clinical and synthetic-data only. It is not for emergencies: call 911 or 988.

### Getting started

1. Install a build from your operator, or run the Flutter project as described in `mobile/DEPLOYMENT_GUIDE.md`.
2. Unlock with a PIN (4–8 digits) or biometrics. The app locks when backgrounded and after the idle timeout (default 5 minutes) so a shared floor device does not stay open.
3. Sign in with an OIDC access token. Development builds may offer a demo person id; production builds do not.
4. **Open synthetic demo** uses local fixtures and no server. A banner warns that a development backend may be using an ephemeral encryption key.

### Role-based mobile use

| Action | provider | nurse | front desk | admin |
|---|---|---|---|---|
| Inbox / acknowledge own alerts | yes | yes | yes | yes |
| Read and reply in threads | yes | yes | no | no |
| Shift handoff checklist | yes | yes | no | no |
| Escalate an alert | yes | yes | yes | yes |
| Optional read-only AI summary | if enabled | if enabled | no | no |

The server remains the authority. Hidden buttons are a convenience; denied records still return 404.

### Inbox triage

Open **Inbox**. Filter by open, urgent, high, assigned, or acknowledged. Urgent alerts sort first. **Acknowledge** asks for confirmation and queues the change with a client request id. If another clinician already changed the alert, the sync inspector shows a **conflict** instead of silently overwriting.

### Threads and offline composer

Open **Threads**, then a conversation. Replies can be queued while offline. Each item shows a sync badge: `queued`, `syncing`, `synced`, `conflict`, or `failed`. Message bodies stay in the encrypted local store.

### Shift handoff

Open **Handoff**. Complete the checklist, write a note, and confirm. The app records a local audit trail and, when a thread exists, queues a sensitive handoff note. Admin deprovision with a named successor remains a server/admin action.

### Escalation

From an alert, choose **Escalate**, enter a reason of at least 12 characters, and confirm. The item stays in the outbox until it syncs. Nothing is dropped automatically.

### Offline conflict resolution

Open **Security → Sync queue and conflicts**. For a conflict, choose **Retry after review** or **Keep local, do not send**. Review the current server state before retrying.

### Biometric lock and security settings

**Security** shows the server URL, idle timeout, and whether TLS pins are configured. **Lock now** returns to the PIN/biometric screen. Sign out wipes the local encrypted cache.

### Optional read-only AI

AI helpers are off by default and hidden when the backend reports AI disabled (`STAFFMISSIVE_AI_ENABLED` and the org `ai_staff_assist` feature). If you turn helpers on, a thread summary is advisory and read-only. Nothing is sent until you queue a normal reply yourself.

The illustrated mobile manual, with Flutter screenshots of every major screen, is [mobile/docs/MOBILE_USER_MANUAL.md](../mobile/docs/MOBILE_USER_MANUAL.md) ([DOCX](../mobile/docs/MOBILE_USER_MANUAL.docx)).

## 10. Condition pathway (synthetic demonstration)

**Synthetic demonstration, not clinical decision support.** This walkthrough uses fictional lab values and fictional people. It is not a diagnosis and not for clinical care.

A physician assistant uses the existing **nurse** role. Pathway pages are not yet in the web UI; staff use the API, and pathway alerts appear on the existing **Worklist**. Screenshots were not regenerated because the web UI pages did not change.

1. An administrator enables the `condition_pathway` feature for the organisation.
2. The administrator adds care relationships so the provider and nurse can see the synthetic patient.
3. Education such as `diabetes-basics` is pinned and approved, as for other patient content.
4. A developer or administrator runs the synthetic lab simulator for `lab-patient-1`. The static identity map attaches those results to `patient-1`.
5. The protocol proposes flags for review. The care team sees content-free worklist alerts labelled as a synthetic demonstration.
6. The provider or nurse confirms or dismisses a flag and records a reason.
7. After confirmation, the clinician releases the results with a written message. Required education is assigned through the existing content-assignment flow.
8. When the patient first views results or opens education, the care team sees a first-open alert. Opening material does not indicate understanding.
9. If released material stays unopened past the protocol window, a worklist alert appears.

Staffmissive is the patient channel for this slice. An optional outbound adapter for a later second channel stays off and does not send live traffic.

See [PATHWAY.md](PATHWAY.md) for the developer walkthrough.

---

Copyright 2026 Roy Woods. Synthetic example data only.
