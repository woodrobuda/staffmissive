#!/usr/bin/env python3
"""Capture deterministic golden outputs from the Python reference for shared workflows.

Synthetic fixtures only. No real PHI. Survey instrument item text is never recorded.
Copyright 2026 Roy Woods.
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

FROZEN = datetime(2026, 12, 19, 12, 0, 0, tzinfo=UTC)
FERNET = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="


def _freeze() -> None:
    import staffmissive.audit as audit
    import staffmissive.db as db
    import staffmissive.features as features
    import staffmissive.main as main
    import staffmissive.models as models
    import staffmissive.safety as safety
    import staffmissive.staff_ai_routes as staff_ai_routes

    def utcnow() -> datetime:
        return FROZEN

    for mod in (db, audit, main, safety, features, staff_ai_routes, models):
        if hasattr(mod, "utcnow"):
            mod.utcnow = utcnow  # type: ignore[attr-defined]


def main() -> None:
    _freeze()
    from fastapi.testclient import TestClient

    from staffmissive.config import Settings
    from staffmissive.db import Base
    from staffmissive.main import create_app
    from staffmissive.seed import seed_demo

    settings = Settings(
        _env_file=None,
        app_env="test",
        staffmissive_database_url="sqlite://",
        staffmissive_allow_demo_identity=True,
        staffmissive_seed_demo_data=False,
        staffmissive_encryption_keys=FERNET,
        staffmissive_fingerprint_key="f" * 40,
        staffmissive_rate_limit_per_minute=10_000,
        staffmissive_guidopress_base_url="https://guidopress.example.test",
    )
    app = create_app(settings)
    Base.metadata.create_all(app.state.db.engine)
    with app.state.db.SessionLocal() as session:
        seed_demo(session, settings)
    client = TestClient(app)
    steps: list[dict] = []

    def call(method: str, path: str, user: str | None = None, body: dict | None = None) -> dict:
        headers = {"X-Demo-User": user} if user else {}
        fn = getattr(client, method.lower())
        kwargs = {"headers": headers}
        if body is not None:
            kwargs["json"] = body
        resp = fn(path, **kwargs)
        try:
            payload = resp.json()
        except ValueError:
            payload = {"detail": resp.text}
        rec = {"method": method, "path": path, "user": user, "status": resp.status_code, "body_out": payload}
        if body is not None:
            rec["body"] = body
        steps.append(rec)
        return payload

    call("GET", "/health")
    call("GET", "/ready")
    call("GET", "/me", "provider-1")
    call("GET", "/provider/patients", "provider-1")
    assigned = call(
        "POST",
        "/surveys/wellbeing-demo/assignments",
        "provider-1",
        {"patient_id": "patient-1", "idempotency_key": "assign-0001"},
    )
    aid = assigned["id"]
    call(
        "POST",
        "/surveys/wellbeing-demo/assignments",
        "provider-1",
        {"patient_id": "patient-1", "idempotency_key": "assign-0001"},
    )
    call("GET", f"/patient/assignments/{aid}", "patient-1")
    call("POST", f"/assignments/{aid}/progress", "patient-1", {"answers": {"q1": 2}, "last_item": "q1"})
    call("POST", f"/assignments/{aid}/responses", "patient-1", {"answers": {"q1": 2, "q2": 3}})
    call("GET", f"/provider/assignments/{aid}/result", "provider-1")
    call("GET", "/patient/assignments", "patient-1")
    thread = call(
        "POST",
        "/messages/threads",
        "provider-1",
        {"patient_id": "patient-1", "subject": "Check-in", "body": "How are you feeling today?"},
    )
    tid = thread["id"]
    call("GET", "/messages/threads", "provider-1")
    call("GET", f"/messages/threads/{tid}/messages", "patient-1")
    call("POST", f"/messages/threads/{tid}/messages", "patient-1", {"body": "Doing well, thank you."})
    call("GET", f"/messages/threads/{tid}/messages", "provider-2")
    call("GET", "/provider/patients", "provider-2")
    call("GET", "/admin/audit/verify", "admin-1")
    call("GET", "/safety/minimums", "admin-1")
    call("GET", "/admin/org-config", "admin-1")
    call("GET", "/staff/ai/status", "provider-1")
    phq = call(
        "POST",
        "/surveys/phq-9/assignments",
        "provider-1",
        {"patient_id": "patient-1", "idempotency_key": "assign-phq1"},
    )
    answers = {f"q{i}": 0 for i in range(1, 10)}
    answers["q9"] = 1
    call("POST", f"/assignments/{phq['id']}/responses", "patient-1", {"answers": answers})
    call("GET", "/staff/alerts", "provider-1")
    call("GET", "/provider/patients/patient-1/trends/phq-9", "provider-1")
    call("GET", "/provider/instruments", "provider-1")
    call("GET", "/admin/care-relationships", "admin-1")
    call("POST", "/messages/threads", "provider-1", {"patient_id": "patient-2", "subject": "x", "body": "y"})

    out = ROOT / "rust" / "fixtures" / "golden" / "core.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(steps, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    fixture = {
        "disclaimer": "Synthetic fixtures only. No real PHI. No survey instrument item text.",
        "people": ["provider-1", "provider-2", "patient-1", "patient-2", "nurse-1", "admin-1"],
        "instruments": ["wellbeing-demo", "phq-9", "gad-7"],
        "frozen_now": "2026-12-19T12:00:00+00:00",
    }
    (ROOT / "rust" / "fixtures" / "synthetic.json").write_text(json.dumps(fixture, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {out} ({len(steps)} steps)")


if __name__ == "__main__":
    main()
