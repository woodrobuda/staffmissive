#!/usr/bin/env python3
# Copyright 2026 Roy Woods
# Licensed under the Apache License, Version 2.0
"""Build MOBILE_USER_MANUAL.docx with embedded Flutter screenshots."""

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor

ROOT = Path(__file__).resolve().parent
SHOTS = ROOT / "screenshots"
OUT = ROOT / "MOBILE_USER_MANUAL.docx"

FIGURES = [
    (
        "01_server_setup_sign_in.png",
        "Figure 1. Server setup and sign-in, including TLS 1.3, pin count, and the ephemeral development-key warning.",
    ),
    ("02_lock_screen.png", "Figure 2. Biometric and PIN lock screen for shared care-team devices."),
    ("03_inbox_triage.png", "Figure 3. Care-team inbox with priority filters and open synthetic alerts."),
    ("04_inbox_urgent_filter.png", "Figure 4. Urgent filter showing only the self-harm item alert."),
    ("05_thread_detail_composer.png", "Figure 5. Thread detail with a queued reply badge and offline composer."),
    ("06_staff_alert_escalation.png", "Figure 6. Escalation form with confirmation and version token."),
    ("07_guidopress_pinned_content.png", "Figure 7. Read-only guidopress pinned content view."),
    ("08_offline_outbox_states.png", "Figure 8. Offline outbox showing queued, conflict, and failed states."),
    ("09_conflict_resolution.png", "Figure 9. User-driven conflict resolution."),
    ("10_security_settings.png", "Figure 10. Security and audit settings."),
    ("11_ai_disabled.png", "Figure 11. Thread view when backend AI is disabled."),
    ("12_ai_summary_advisory.png", "Figure 12. Read-only advisory AI summary."),
    ("13_shift_handoff.png", "Figure 13. Shift handoff checklist."),
    ("14_nurse_inbox.png", "Figure 14. Nurse inbox with the same synthetic triage queue."),
    ("15_front_desk_threads_denied.png", "Figure 15. Front desk Threads tab refuses clinical content."),
    ("16_nurse_security_role.png", "Figure 16. Nurse security screen showing role nurse-1."),
]


def add_heading(doc: Document, text: str, level: int = 1) -> None:
    doc.add_heading(text, level=level)


def add_para(doc: Document, text: str, *, italic: bool = False, bold: bool = False) -> None:
    p = doc.add_paragraph()
    run = p.add_run(text)
    run.italic = italic
    run.bold = bold
    run.font.size = Pt(11)
    run.font.color.rgb = RGBColor(0x10, 0x2A, 0x33)


def add_figure(doc: Document, filename: str, caption: str) -> None:
    path = SHOTS / filename
    if not path.is_file():
        raise SystemExit(f"Missing screenshot: {path}")
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.add_run().add_picture(str(path), width=Inches(3.15))
    cap = doc.add_paragraph()
    cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = cap.add_run(caption)
    run.italic = True
    run.font.size = Pt(10)


def main() -> None:
    doc = Document()
    section = doc.sections[0]
    section.top_margin = Inches(0.8)
    section.bottom_margin = Inches(0.8)
    section.left_margin = Inches(0.9)
    section.right_margin = Inches(0.9)

    add_heading(doc, "staffmissive mobile user manual")
    add_para(doc, "Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.")
    add_para(
        doc,
        "SYNTHETIC DATA ONLY. staffmissive is a research and non-clinical reference. "
        "It is not a medical device, is not validated for clinical use, and must never hold real patient data (PHI). "
        "All names, identifiers, messages, and screenshots in this manual are synthetic examples.",
        italic=True,
    )
    add_para(
        doc,
        "Screenshots were rendered from the actual Flutter UI at a 390x844 phone viewport and 3.0x device pixel ratio. "
        "Text uses Roboto and Material Icons from the Flutter SDK.",
    )

    add_heading(doc, "1. Getting started", 1)
    add_para(doc, "staffmissive is not for emergencies. Call 911, or call or text 988 in a mental health crisis.")
    add_para(doc, "1. Install a build from your operator, or follow DEPLOYMENT_GUIDE.md.")
    add_para(doc, "2. Create a 4-8 digit PIN, or unlock with biometrics.")
    add_para(doc, "3. Sign in with an OIDC access token. Development builds may offer a demo person id.")
    add_para(
        doc, "4. Open synthetic demo loads local fixtures. A banner warns about ephemeral development encryption keys."
    )
    add_figure(doc, *FIGURES[0])
    add_figure(doc, *FIGURES[1])

    add_heading(doc, "2. Role-based use cases", 1)
    add_para(
        doc,
        "Roles come from GET /me. The server remains the authority "
        "and returns 404 for records outside your care relationships.",
    )
    add_para(doc, "Provider: triage alerts, reply in threads, complete handoffs, and escalate.")
    add_para(doc, "Nurse: same inbox and thread workflows. Survey assignment remains a provider API capability.")
    add_figure(doc, *FIGURES[13])
    add_figure(doc, *FIGURES[15])
    add_para(doc, "Front desk: alerts addressed to you are visible. Clinical threads are refused.")
    add_figure(doc, *FIGURES[14])
    add_para(
        doc,
        "Administrator: use Security for lock, sync, and disclaimer review. "
        "Clinical threads stay hidden unless you are also in a care relationship.",
    )

    add_heading(doc, "3. Workflow use cases", 1)
    add_heading(doc, "Inbox triage", 2)
    add_para(
        doc, "Open Inbox. Filter by open, urgent, high, assigned, or acknowledged. Acknowledge asks for confirmation."
    )
    add_figure(doc, *FIGURES[2])
    add_figure(doc, *FIGURES[3])
    add_heading(doc, "Threads and reply composer", 2)
    add_para(doc, "Open a thread and queue a reply. Sync badges show queued, syncing, synced, conflict, or failed.")
    add_figure(doc, *FIGURES[4])
    add_heading(doc, "Escalation", 2)
    add_para(doc, "From an alert, choose Escalate, enter a reason of at least 12 characters, confirm, and queue.")
    add_figure(doc, *FIGURES[5])
    add_heading(doc, "Shift handoff", 2)
    add_para(doc, "Complete the checklist, write a note, and confirm. Admin deprovision remains a server action.")
    add_figure(doc, *FIGURES[12])
    add_heading(doc, "guidopress pinned content", 2)
    add_para(doc, "Security -> Pinned education content shows a read-only clinician-approved snapshot.")
    add_figure(doc, *FIGURES[6])

    add_heading(doc, "4. Offline sync and conflict resolution", 1)
    add_para(doc, "Every mutation receives a client request id. The durable outbox never silently drops work.")
    add_figure(doc, *FIGURES[7])
    add_para(doc, "On conflict, review the server state, then Retry after review or Keep local, do not send.")
    add_figure(doc, *FIGURES[8])

    add_heading(doc, "5. Security, encryption, and lock", 1)
    add_para(
        doc,
        "Tokens and the local database key live in Keychain or Keystore. "
        "The cache is AES-256-GCM. Server encryption keys never ship in the app.",
    )
    add_para(
        doc, "Idle timeout defaults to 5 minutes. The app locks on background. Release builds refuse cleartext HTTP."
    )
    add_figure(doc, *FIGURES[9])

    add_heading(doc, "6. Optional read-only AI", 1)
    add_para(
        doc,
        "AI helpers are off by default and hidden when the backend AI switch is off. "
        "Summaries are advisory and never sent automatically.",
    )
    add_figure(doc, *FIGURES[10])
    add_figure(doc, *FIGURES[11])

    add_heading(doc, "7. Accessibility", 1)
    add_para(
        doc,
        "Dynamic Type is supported up to 200%. TalkBack and VoiceOver use semantic labels. "
        "Tap targets are at least 48 dp / 44 pt. Focus order follows the visual layout.",
    )

    add_heading(doc, "8. Troubleshooting", 1)
    add_para(doc, "App locked: enter your PIN or use biometrics.")
    add_para(doc, "Ephemeral-key warning: development or synthetic session; do not enter real data.")
    add_para(doc, "queued / conflict / failed badges: open Security → Sync queue and conflicts.")
    add_para(doc, "AI controls missing: backend AI is disabled, or the Settings switch is off.")
    add_para(doc, "TLS or pin error: check the server certificate. Release builds refuse HTTP.")

    add_heading(doc, "9. Regenerating screenshots", 1)
    add_para(doc, "From mobile/: flutter test test/screenshot_manual_test.dart")
    add_para(doc, "Then: python3 mobile/docs/build_manual_docx.py")

    add_para(doc, "Copyright 2026 Roy Woods. Synthetic example data only.", bold=True)
    doc.save(OUT)
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    main()
