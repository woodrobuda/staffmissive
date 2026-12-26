# staffmissive mobile user manual

Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.

> **SYNTHETIC DATA ONLY.** staffmissive is a research and non-clinical reference. It is not a medical device, is not validated for clinical use, and must never hold real patient data (PHI). All names, identifiers, messages, and screenshots in this manual are synthetic examples.

This illustrated manual covers the iOS and Android care-team app in `mobile/`. Screenshots were rendered from the actual Flutter UI at a 390×844 phone viewport and 3.0× device pixel ratio, using synthetic fixtures only. Text uses the Roboto and Material Icons fonts from the Flutter SDK, not placeholder glyphs.

The web UI manual remains [docs/USER_MANUAL.md](../../docs/USER_MANUAL.md). Architecture, threat model, and release steps are in [ARCHITECTURE.md](../ARCHITECTURE.md), [THREAT_MODEL.md](../THREAT_MODEL.md), and [DEPLOYMENT_GUIDE.md](../DEPLOYMENT_GUIDE.md).

## Contents

1. Getting started
2. Role-based use cases
3. Workflow use cases
4. Offline sync and conflict resolution
5. Security, encryption, and lock
6. Optional read-only AI
7. Accessibility
8. Troubleshooting
9. Regenerating screenshots

## 1. Getting started

staffmissive is not for emergencies. Call 911, or call or text 988 in a mental health crisis. Messages are not monitored for emergencies.

1. Install a build from your operator, or follow [DEPLOYMENT_GUIDE.md](../DEPLOYMENT_GUIDE.md).
2. Create a 4–8 digit PIN, or unlock with biometrics.
3. Sign in with an OIDC access token from your identity provider. Development builds may also offer a demo person id. Production builds do not.
4. **Open synthetic demo (no server)** loads local fixtures for training. A banner warns when the session may be talking to a development backend that uses an ephemeral encryption key.

![Figure 1. Server setup and sign-in, including TLS 1.3, pin count, and the ephemeral development-key warning.](screenshots/01_server_setup_sign_in.png)

*Figure 1. Server setup and sign-in. HTTPS / TLS 1.3 is required in release builds. The yellow banner is the synthetic-data and ephemeral-key warning.*

![Figure 2. Biometric and PIN lock screen for shared care-team devices.](screenshots/02_lock_screen.png)

*Figure 2. App lock. The app locks at startup, after the idle timeout, and when backgrounded. Unlock with PIN or biometrics.*

## 2. Role-based use cases

Roles come from the staffmissive API (`GET /me`). Hidden controls are a convenience; the server still returns 404 for records outside your care relationships.

| Action | provider | nurse | front desk | admin |
|---|---|---|---|---|
| Inbox / acknowledge own alerts | yes | yes | yes | yes |
| Read and reply in threads | yes | yes | no | no |
| Shift handoff checklist | yes | yes | no | no |
| Escalate an alert | yes | yes | yes | yes |
| Optional read-only AI summary | if enabled | if enabled | no | no |

### Provider

Providers triage alerts, open threads, queue replies, complete shift handoffs, and escalate. See Figures 3–6 and 13.

### Nurse

Nurses use the same inbox and thread workflows. Survey assignment remains a provider capability on the API.

![Figure 14. Nurse inbox with the same synthetic triage queue.](screenshots/14_nurse_inbox.png)

*Figure 14. Nurse inbox. Synthetic alerts are addressed to the signed-in staff member.*

![Figure 16. Nurse security screen showing role nurse-1.](screenshots/16_nurse_security_role.png)

*Figure 16. Nurse security settings. The signed-in role is shown as `nurse-1 (nurse)`.*

### Front desk

Front desk staff can see alerts addressed to them. Clinical threads are refused.

![Figure 15. Front desk Threads tab refuses clinical content.](screenshots/15_front_desk_threads_denied.png)

*Figure 15. Front desk role cannot read clinical threads.*

### Administrator

Administrators use Security for lock, sync, and disclaimer review. Clinical thread content stays hidden unless the administrator is also in a care relationship.

## 3. Workflow use cases

### Inbox triage

Open **Inbox**. Filter by open, urgent, high, assigned, or acknowledged. Urgent items sort first. **Acknowledge** asks for confirmation and queues an audited server call.

![Figure 3. Care-team inbox with priority filters and open synthetic alerts.](screenshots/03_inbox_triage.png)

*Figure 3. Inbox and triage. Urgent and high synthetic alerts for patient-1.*

![Figure 4. Urgent filter showing only the self-harm item alert.](screenshots/04_inbox_urgent_filter.png)

*Figure 4. Priority filtering. The urgent queue shows the synthetic `self_harm_item` alert.*

### Threads and reply composer

Open **Threads**, then a conversation. The composer can queue a reply while offline. Delivery state appears as a badge (`queued`, `syncing`, `synced`, `conflict`, `failed`).

![Figure 5. Thread detail with a queued reply badge and offline composer.](screenshots/05_thread_detail_composer.png)

*Figure 5. Thread detail and reply composer. The queued badge marks a local reply that has not yet synced.*

### Escalation

From an alert, choose **Escalate**, enter a reason of at least 12 characters, confirm, and queue. The local audit trail stays on the device until sync.

![Figure 6. Escalation form with confirmation and version token.](screenshots/06_staff_alert_escalation.png)

*Figure 6. Escalation workflow. Confirmation is required before the item is queued.*

### Shift handoff

Open **Handoff**. Complete the checklist, write a note, and confirm. Clinician departure reassignment remains an admin API action.

![Figure 13. Shift handoff checklist.](screenshots/13_shift_handoff.png)

*Figure 13. Structured shift-handoff checklist. Submit stays disabled until every item and the confirmation box are complete.*

### guidopress pinned content

Open **Security → Pinned education content**. The app reads a clinician-approved guidopress snapshot through staffmissive. It never authors or publishes content.

![Figure 7. Read-only guidopress pinned content view.](screenshots/07_guidopress_pinned_content.png)

*Figure 7. guidopress pinned snapshot: slug, revision, SHA-256, and synthetic body.*

## 4. Offline sync and conflict resolution

Every mutation receives a client request id. The durable outbox keeps work until it syncs. Items are never silently dropped.

![Figure 8. Offline outbox showing queued, conflict, and failed states.](screenshots/08_offline_outbox_states.png)

*Figure 8. Durable outbox with queued, conflict, and failed synthetic items.*

If another clinician changed the same alert, the item enters **conflict**. Review the server state, then choose **Retry after review** or **Keep local, do not send**.

![Figure 9. User-driven conflict resolution.](screenshots/09_conflict_resolution.png)

*Figure 9. Conflict resolution. The clinician must choose retry or keep-local.*

Open the inspector from **Security → Sync queue and conflicts**. **Retry sync** flushes queued items.

## 5. Security, encryption, and lock

- Tokens and the local database key live in iOS Keychain or Android Keystore.
- The offline cache is AES-256-GCM. Server `STAFFMISSIVE_ENCRYPTION_KEYS` never ship in the app or in git.
- Development servers without keys generate an ephemeral cipher; the app shows a warning. Do not enter real PHI.
- Release builds refuse cleartext HTTP. Optional TLS pins are shown as a count.
- Idle timeout defaults to 5 minutes. The app locks on background. Android uses `FLAG_SECURE`; iOS shows a privacy cover.

![Figure 10. Security and audit settings.](screenshots/10_security_settings.png)

*Figure 10. Security settings: idle timeout, lock-on-background, TLS pins, local encryption posture, ephemeral-key warning, and non-clinical disclaimer.*

**Lock now** returns to Figure 2. **Sign out and wipe local cache** clears the encrypted store.

## 6. Optional read-only AI

AI helpers are off by default. They appear only when `GET /staff/ai/status` reports enabled **and** you turn on **Show optional read-only AI helpers**. Summaries are advisory. Nothing is sent until you queue a normal reply.

![Figure 11. Thread view when backend AI is disabled.](screenshots/11_ai_disabled.png)

*Figure 11. AI-disabled state. The thread composer is available; AI summary controls are hidden.*

![Figure 12. Read-only advisory AI summary.](screenshots/12_ai_summary_advisory.png)

*Figure 12. Advisory AI summary. The label says the text is for the care team only and must be verified against the thread.*

## 7. Accessibility

- Dynamic Type / text scaling is supported up to 200%.
- TalkBack and VoiceOver use semantic labels on banners, priority chips, and sync badges.
- Tap targets are at least 48 dp / 44 pt.
- Focus order follows the visual top-to-bottom layout on each screen.
- High-contrast clinical colours are used for body text, urgent, and high priority.

## 8. Troubleshooting

| What you see | What to do |
|---|---|
| App locked | Enter your PIN or use biometrics. The lock is intentional on shared devices. |
| Ephemeral-key warning | You are on a development or synthetic session. Do not enter real data. |
| Sync badge `queued` | The device is offline or waiting to retry. Open the sync inspector. |
| Sync badge `conflict` | Another clinician changed the record. Review, then retry or keep local. |
| Sync badge `failed` | Read the error. A 401 means sign in again. |
| AI controls missing | Backend AI is disabled, or the Settings switch is off. |
| Threads “cannot read” | Your role has no clinical message capability. |
| TLS / pin error | Check the server certificate and configured pins. Release builds refuse HTTP. |

## 9. Regenerating screenshots

From `mobile/`:

```bash
flutter pub get
flutter test test/screenshot_manual_test.dart
```

The test loads Roboto and Material Icons from the Flutter SDK (`bin/cache/artifacts/material_fonts/`), renders each screen at 390×844 logical pixels and 3.0× `devicePixelRatio`, and writes PNGs to `mobile/docs/screenshots/`. CI runs the same `flutter test` suite.

Regenerate the Word manual after screenshots change:

```bash
python3 mobile/docs/build_manual_docx.py
```

---

Copyright 2026 Roy Woods. Synthetic example data only.
