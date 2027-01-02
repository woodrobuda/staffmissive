"""Synthetic lab-results simulator. Development/test only. Not clinical decision support.

Usage:
    python -m staffmissive.lab_simulator --patient lab-patient-1 --scenario elevated
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from .config import Settings, get_settings
from .crypto import FieldCipher
from .db import Database
from .pathway import evaluate_patient, load_protocol_yaml, resolve_patient, store_observation

SCENARIOS = {
    "elevated": {
        "hba1c": (6.8, 7.1, 7.4),
        "fasting_glucose": (130.0, 138.0, 142.0),
        "egfr": (72.0, 68.0, 55.0),
        "uacr": (18.0, 22.0, 36.0),
    },
    "normal": {
        "hba1c": (5.4, 5.5, 5.4),
        "fasting_glucose": (92.0, 95.0, 94.0),
        "egfr": (90.0, 88.0, 91.0),
        "uacr": (12.0, 11.0, 13.0),
    },
}


def emit(
    db: Session,
    cipher: FieldCipher,
    *,
    org: str,
    source_patient_id: str,
    scenario: str = "elevated",
    correlation_id: str = "pw-sim-0001",
    now: datetime | None = None,
    evaluate: bool = True,
) -> dict[str, Any]:
    if scenario not in SCENARIOS:
        raise ValueError(f"unknown scenario {scenario}")
    patient_id = resolve_patient(org, "lab-sim", source_patient_id)
    if patient_id is None:
        raise LookupError("unresolved synthetic identity")
    proto, _, _ = load_protocol_yaml()
    by_name = {item["name"]: item for item in proto["signals"]["observations"]}
    now = now or datetime.now(UTC)
    stored = []
    for month_index, months_ago in enumerate((6, 3, 0)):
        effective = now - timedelta(days=months_ago * 30)
        for name, values in SCENARIOS[scenario].items():
            spec = by_name[name]
            source_record_id = f"{source_patient_id}-{name}-m{month_index}"
            obs = store_observation(
                db,
                cipher,
                org=org,
                patient_id=patient_id,
                code=spec["loinc"],
                display=spec["display"],
                unit=spec["unit"],
                value=values[month_index],
                effective_at=effective,
                source_system="lab-sim",
                source_record_id=source_record_id,
                correlation_id=correlation_id,
            )
            stored.append(obs.source_record_id)
    flags = []
    if evaluate:
        flags = [
            f.id
            for f in evaluate_patient(
                db, cipher, org=org, patient_id=patient_id, correlation_id=correlation_id, now=now
            )
        ]
    return {
        "patient_id": patient_id,
        "source_patient_id": source_patient_id,
        "scenario": scenario,
        "observations": stored,
        "flag_ids": flags,
        "correlation_id": correlation_id,
        "label": "Synthetic demonstration, not clinical decision support",
    }


def main() -> None:  # pragma: no cover - thin CLI wrapper
    parser = argparse.ArgumentParser(description="Emit synthetic lab observations for the diabetes pathway.")
    parser.add_argument("--org", default="clinic-1")
    parser.add_argument("--patient", default="lab-patient-1")
    parser.add_argument("--scenario", default="elevated", choices=sorted(SCENARIOS))
    parser.add_argument("--correlation-id", default="pw-sim-0001")
    args = parser.parse_args()
    settings: Settings = get_settings()
    if settings.is_production:
        raise SystemExit("lab simulator is disabled in staging/production")
    cipher = FieldCipher(settings.encryption_keys, settings.staffmissive_fingerprint_key)
    with Database(settings.staffmissive_database_url).SessionLocal() as db:
        result = emit(
            db,
            cipher,
            org=args.org,
            source_patient_id=args.patient,
            scenario=args.scenario,
            correlation_id=args.correlation_id,
        )
        db.commit()
        # Content-free CLI summary: counts and labels only, no patient or observation identifiers.
        print(
            json.dumps(
                {
                    "observations": len(result["observations"]),
                    "flags": len(result["flag_ids"]),
                    "scenario": result["scenario"],
                    "label": result["label"],
                }
            )
        )


if __name__ == "__main__":  # pragma: no cover
    main()
