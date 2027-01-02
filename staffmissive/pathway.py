"""Condition-pathway engine: protocol load, identity mapping, rule flags, review, release, engagement.

Synthetic demonstration only. Not clinical decision support. Rules propose flags for review;
a clinician confirms or dismisses. Nothing is released automatically.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit, orgconfig, safety
from .access import active_relationship, care_team, org_person
from .channel import SYNTHETIC_LABEL, ChannelRelease, PatientChannelAdapter
from .crypto import FieldCipher
from .db import utcnow
from .models import (
    ConditionFlag,
    ConditionFlagEvidence,
    ContentAssignment,
    ContentPin,
    Observation,
    PathwayRelease,
    Person,
    ProtocolDefinition,
)

HERE = Path(__file__).resolve().parent
PROTOCOL_PATH = HERE / "protocols" / "diabetes-v1.yaml"
IDENTITY_MAP_PATH = HERE / "identity_map.yaml"
LOINC = "http://loinc.org"
PROPOSER = "system:pathway"
ENGAGEMENT_LABEL = "Observed access only. Does not indicate understanding."
REVIEW_ROLES = ("provider", "nurse")


def feature_on(db: Session, org: str) -> bool:
    return bool(orgconfig.effective(db, org).features.condition_pathway)


def load_protocol_yaml(path: Path = PROTOCOL_PATH) -> tuple[dict[str, Any], str, str]:
    raw = path.read_text(encoding="utf-8")
    data = yaml.safe_load(raw)
    if not isinstance(data, dict) or data.get("protocol") != "diabetes-v1":
        raise ValueError("diabetes-v1 protocol is missing or invalid")
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return data, raw, digest


def load_identity_map(path: Path = IDENTITY_MAP_PATH) -> dict[tuple[str, str, str], str]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    out: dict[tuple[str, str, str], str] = {}
    for row in data.get("mappings", []):
        out[(row["organization_id"], row["source_system"], row["source_id"])] = row["staffmissive_patient_id"]
    return out


def resolve_patient(org: str, source_system: str, source_id: str) -> str | None:
    return load_identity_map().get((org, source_system, source_id))


def ensure_protocol(db: Session, org: str) -> ProtocolDefinition:
    data, raw, digest = load_protocol_yaml()
    row = db.scalars(
        select(ProtocolDefinition).where(
            ProtocolDefinition.organization_id == org,
            ProtocolDefinition.key == data["key"],
            ProtocolDefinition.version == int(data["version"]),
        )
    ).first()
    if row is not None:
        return row
    row = ProtocolDefinition(
        organization_id=org,
        key=str(data["key"]),
        version=int(data["version"]),
        title=str(data["title"]),
        definition_yaml=raw,
        sha256=digest,
    )
    db.add(row)
    db.flush()
    audit.record(db, org=org, actor=PROPOSER, action="protocol.load", rtype="protocol", rid=f"{row.key}@{row.version}")
    return row


def store_observation(
    db: Session,
    cipher: FieldCipher,
    *,
    org: str,
    patient_id: str,
    code: str,
    display: str,
    unit: str,
    value: float,
    effective_at: datetime,
    source_system: str,
    source_record_id: str,
    correlation_id: str,
    actor: str = PROPOSER,
) -> Observation:
    existing = db.scalars(
        select(Observation).where(
            Observation.organization_id == org,
            Observation.source_system == source_system,
            Observation.source_record_id == source_record_id,
        )
    ).first()
    if existing is not None:
        return existing
    obs = Observation(
        organization_id=org,
        patient_id=patient_id,
        code_system=LOINC,
        code=code,
        display=display,
        unit=unit,
        value_ciphertext=cipher.encrypt(repr(float(value))),
        effective_at=effective_at,
        status="final",
        source_system=source_system,
        source_record_id=source_record_id,
        correlation_id=correlation_id,
    )
    db.add(obs)
    db.flush()
    audit.record(db, org=org, actor=actor, action="observation.received", rtype="observation", rid=obs.id)
    return obs


def _compare(value: float, op: str, threshold: float) -> bool:
    if op == ">=":
        return value >= threshold
    if op == ">":
        return value > threshold
    if op == "<=":
        return value <= threshold
    if op == "<":
        return value < threshold
    raise ValueError(f"unsupported operator {op}")


def _obs_value(cipher: FieldCipher, obs: Observation) -> float:
    return float(cipher.decrypt(obs.value_ciphertext))


def _windowed(
    db: Session, cipher: FieldCipher, patient_id: str, code: str, window_months: int, now: datetime
) -> list[Observation]:
    cutoff = now - timedelta(days=window_months * 30)
    rows = db.scalars(
        select(Observation)
        .where(
            Observation.patient_id == patient_id,
            Observation.code == code,
            Observation.status == "final",
            Observation.effective_at >= cutoff,
        )
        .order_by(Observation.effective_at)
    ).all()
    return list(rows)


def _proposal(
    *,
    patient_id: str,
    kind: str,
    parent_flag_id: int | None,
    code_system: str,
    code: str,
    display: str,
    protocol: ProtocolDefinition,
    evidence_ids: list[str],
    correlation_id: str,
    idempotency_key: str,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "patient_ref": {"system": "staffmissive", "id": patient_id},
        "kind": kind,
        "code_system": code_system,
        "code": code,
        "display": display,
        "origin": "rule",
        "protocol": {"key": protocol.key, "version": protocol.version, "sha256": protocol.sha256},
        "evidence": [{"observation_source_record_id": sid, "role": "supporting"} for sid in evidence_ids],
        "correlation_id": correlation_id,
        "idempotency_key": idempotency_key,
        "label": SYNTHETIC_LABEL,
        "review": "flag for review",
    }
    if parent_flag_id is not None:
        body["parent_flag_id"] = parent_flag_id
    return body


def _open_flag(db: Session, org: str, patient_id: str, code: str, kind: str) -> ConditionFlag | None:
    return db.scalars(
        select(ConditionFlag).where(
            ConditionFlag.organization_id == org,
            ConditionFlag.patient_id == patient_id,
            ConditionFlag.code == code,
            ConditionFlag.kind == kind,
            ConditionFlag.status.in_(("proposed", "under_review", "confirmed")),
        )
    ).first()


def _alert_care_team(
    db: Session, *, org: str, patient_id: str, kind: str, ref: str, flag_id: int, correlation_id: str, priority: str
) -> int:
    n = 0
    for rid in care_team(db, org, patient_id):
        person = db.get(Person, rid)
        if person is None or person.role not in REVIEW_ROLES:
            continue
        if safety.raise_alert(
            db,
            org=org,
            kind=kind,
            recipient_id=rid,
            ref=ref,
            patient_id=patient_id,
            priority=priority,
            detail={
                "flag_id": flag_id,
                "correlation_id": correlation_id,
                "label": SYNTHETIC_LABEL,
                "review": "flag for review",
            },
            actor=PROPOSER,
        ):
            n += 1
    return n


def evaluate_patient(
    db: Session,
    cipher: FieldCipher,
    *,
    org: str,
    patient_id: str,
    correlation_id: str,
    now: datetime | None = None,
) -> list[ConditionFlag]:
    now = now or utcnow()
    protocol_row = ensure_protocol(db, org)
    proto, _, _ = load_protocol_yaml()
    by_name = {item["name"]: item for item in proto["signals"]["observations"]}
    window = int(proto["flag_rule"]["window_months"])
    created: list[ConditionFlag] = []

    supporting: list[Observation] = []
    matched = False
    for criterion in proto["flag_rule"]["criteria"]["any_of"]:
        spec = by_name[criterion["observation"]]
        rows = _windowed(db, cipher, patient_id, spec["loinc"], window, now)
        hits = [r for r in rows if _compare(_obs_value(cipher, r), criterion["op"], float(criterion["value"]))]
        if len(hits) >= int(criterion["min_count"]):
            matched = True
            supporting.extend(hits)

    parent: ConditionFlag | None = None
    if matched and _open_flag(db, org, patient_id, proto["condition"]["code"], "condition") is None:
        evidence_ids = [o.source_record_id for o in supporting]
        idem = f"flag-{correlation_id}-condition"
        proposal = _proposal(
            patient_id=patient_id,
            kind="condition",
            parent_flag_id=None,
            code_system=proto["condition"]["system"],
            code=proto["condition"]["code"],
            display=proto["condition"]["display"],
            protocol=protocol_row,
            evidence_ids=evidence_ids,
            correlation_id=correlation_id,
            idempotency_key=idem,
        )
        parent = ConditionFlag(
            organization_id=org,
            patient_id=patient_id,
            kind="condition",
            code_system=proto["condition"]["system"],
            code=proto["condition"]["code"],
            display=proto["condition"]["display"],
            origin="rule",
            protocol_key=protocol_row.key,
            protocol_version=protocol_row.version,
            protocol_sha256=protocol_row.sha256,
            status="proposed",
            proposed_by=PROPOSER,
            correlation_id=correlation_id,
            idempotency_key=idem,
            proposal_json=json.dumps(proposal, sort_keys=True),
        )
        db.add(parent)
        db.flush()
        for obs in supporting:
            db.add(ConditionFlagEvidence(flag_id=parent.id, observation_id=obs.id, role="supporting"))
        audit.record(db, org=org, actor=PROPOSER, action="condition.flagged", rtype="condition_flag", rid=parent.id)
        _alert_care_team(
            db,
            org=org,
            patient_id=patient_id,
            kind="condition_flag_review",
            ref=f"flag:{parent.id}",
            flag_id=parent.id,
            correlation_id=correlation_id,
            priority="high",
        )
        created.append(parent)
    else:
        parent = _open_flag(db, org, patient_id, proto["condition"]["code"], "condition")

    for comp in proto["flag_rule"]["complication_flags"]:
        spec = by_name[comp["observation"]]
        rows = _windowed(db, cipher, patient_id, spec["loinc"], window, now)
        hits = [r for r in rows if _compare(_obs_value(cipher, r), comp["op"], float(comp["value"]))]
        if not hits:
            continue
        if _open_flag(db, org, patient_id, str(comp["code"]), "complication_signal") is not None:
            continue
        idem = f"flag-{correlation_id}-{comp['name']}"
        proposal = _proposal(
            patient_id=patient_id,
            kind="complication_signal",
            parent_flag_id=parent.id if parent is not None else None,
            code_system=proto["condition"]["system"],
            code=str(comp["code"]),
            display=str(comp["display"]),
            protocol=protocol_row,
            evidence_ids=[o.source_record_id for o in hits],
            correlation_id=correlation_id,
            idempotency_key=idem,
        )
        flag = ConditionFlag(
            organization_id=org,
            patient_id=patient_id,
            kind="complication_signal",
            parent_flag_id=parent.id if parent is not None else None,
            code_system=proto["condition"]["system"],
            code=str(comp["code"]),
            display=str(comp["display"]),
            origin="rule",
            protocol_key=protocol_row.key,
            protocol_version=protocol_row.version,
            protocol_sha256=protocol_row.sha256,
            status="proposed",
            proposed_by=PROPOSER,
            correlation_id=correlation_id,
            idempotency_key=idem,
            proposal_json=json.dumps(proposal, sort_keys=True),
        )
        db.add(flag)
        db.flush()
        for obs in hits:
            db.add(ConditionFlagEvidence(flag_id=flag.id, observation_id=obs.id, role="supporting"))
        audit.record(db, org=org, actor=PROPOSER, action="complication.flagged", rtype="condition_flag", rid=flag.id)
        _alert_care_team(
            db,
            org=org,
            patient_id=patient_id,
            kind="complication_flag_review",
            ref=f"flag:{flag.id}",
            flag_id=flag.id,
            correlation_id=correlation_id,
            priority="high",
        )
        created.append(flag)
    return created


def flag_out(db: Session, cipher: FieldCipher, flag: ConditionFlag) -> dict[str, Any]:
    evidence = db.scalars(select(ConditionFlagEvidence).where(ConditionFlagEvidence.flag_id == flag.id)).all()
    obs_out = []
    for ev in evidence:
        obs = db.get(Observation, ev.observation_id)
        if obs is None:
            continue
        obs_out.append(
            {
                "id": obs.id,
                "source_record_id": obs.source_record_id,
                "code": obs.code,
                "display": obs.display,
                "value": _obs_value(cipher, obs),
                "unit": obs.unit,
                "effective_at": obs.effective_at.isoformat(),
                "role": ev.role,
            }
        )
    reason = cipher.decrypt(flag.reason_ciphertext) if flag.reason_ciphertext else None
    return {
        "id": flag.id,
        "patient_id": flag.patient_id,
        "kind": flag.kind,
        "parent_flag_id": flag.parent_flag_id,
        "code_system": flag.code_system,
        "code": flag.code,
        "display": flag.display,
        "origin": flag.origin,
        "status": flag.status,
        "protocol": {"key": flag.protocol_key, "version": flag.protocol_version, "sha256": flag.protocol_sha256},
        "correlation_id": flag.correlation_id,
        "proposal": json.loads(flag.proposal_json),
        "evidence": obs_out,
        "reviewed_by": flag.reviewed_by,
        "reviewed_at": flag.reviewed_at.isoformat() if flag.reviewed_at else None,
        "reason": reason,
        "label": SYNTHETIC_LABEL,
        "review": "flag for review",
    }


def review_flag(
    db: Session,
    cipher: FieldCipher,
    *,
    flag: ConditionFlag,
    actor_id: str,
    actor_role: str,
    action: str,
    reason: str,
) -> ConditionFlag:
    if actor_role not in REVIEW_ROLES:
        raise PermissionError("review role required")
    proto, _, _ = load_protocol_yaml()
    if actor_role not in proto["confirmation"]["confirm_roles"]:
        raise PermissionError("role cannot confirm or dismiss")
    if flag.status not in ("proposed", "under_review"):
        raise ValueError("flag is not open for review")
    flag.status = "confirmed" if action == "confirm" else "dismissed"
    flag.reviewed_by = actor_id
    flag.reviewed_at = utcnow()
    flag.reason_ciphertext = cipher.encrypt(reason)
    audit.record(
        db,
        org=flag.organization_id,
        actor=actor_id,
        action=f"condition.{flag.status}",
        rtype="condition_flag",
        rid=flag.id,
    )
    if flag.status == "confirmed":
        _alert_care_team(
            db,
            org=flag.organization_id,
            patient_id=flag.patient_id,
            kind="condition_confirmed",
            ref=f"flag:{flag.id}",
            flag_id=flag.id,
            correlation_id=flag.correlation_id,
            priority="normal",
        )
    return flag


def _assign_slug(db: Session, *, org: str, actor_id: str, patient_id: str, slug: str) -> ContentAssignment | None:
    pin = db.scalars(
        select(ContentPin).where(
            ContentPin.organization_id == org,
            ContentPin.slug == slug,
            ContentPin.approved_at.is_not(None),
            ContentPin.recalled_at.is_(None),
        )
    ).first()
    if pin is None:
        return None
    existing = db.scalars(
        select(ContentAssignment).where(
            ContentAssignment.patient_id == patient_id,
            ContentAssignment.slug == pin.slug,
            ContentAssignment.revision == pin.revision,
        )
    ).first()
    if existing is not None:
        return existing
    ca = ContentAssignment(
        organization_id=org, provider_id=actor_id, patient_id=patient_id, slug=pin.slug, revision=pin.revision
    )
    db.add(ca)
    db.flush()
    audit.record(db, org=org, actor=actor_id, action="content.assign", rtype="content_assignment", rid=ca.id)
    return ca


def release_flag(
    db: Session,
    cipher: FieldCipher,
    adapter: PatientChannelAdapter,
    *,
    flag: ConditionFlag,
    actor_id: str,
    message: str,
    education_slugs: list[str] | None = None,
) -> PathwayRelease:
    if flag.status != "confirmed" or flag.kind != "condition":
        raise ValueError("only a confirmed condition flag can be released")
    existing = db.scalars(select(PathwayRelease).where(PathwayRelease.flag_id == flag.id)).first()
    if existing is not None:
        return existing
    proto, _, _ = load_protocol_yaml()
    slugs = education_slugs or [item["slug"] for item in proto["education"]["bundle"] if item.get("required")]
    assignment_ids: list[int] = []
    for slug in slugs:
        ca = _assign_slug(db, org=flag.organization_id, actor_id=actor_id, patient_id=flag.patient_id, slug=slug)
        if ca is None:
            raise LookupError(slug)
        assignment_ids.append(ca.id)
    evidence = db.scalars(select(ConditionFlagEvidence).where(ConditionFlagEvidence.flag_id == flag.id)).all()
    obs_ids = [ev.observation_id for ev in evidence]
    now = utcnow()
    for oid in obs_ids:
        obs = db.get(Observation, oid)
        if obs is not None and obs.released_at is None:
            obs.released_at, obs.released_by = now, actor_id
    rel = PathwayRelease(
        organization_id=flag.organization_id,
        patient_id=flag.patient_id,
        flag_id=flag.id,
        released_by=actor_id,
        message_ciphertext=cipher.encrypt(message),
        observation_ids=json.dumps(obs_ids),
        education_assignment_ids=json.dumps(assignment_ids),
        correlation_id=flag.correlation_id,
        channel="staffmissive",
    )
    db.add(rel)
    db.flush()
    audit.record(
        db, org=flag.organization_id, actor=actor_id, action="results.released", rtype="pathway_release", rid=rel.id
    )
    mapped = _mapped_id(flag.organization_id, flag.patient_id)
    adapter.deliver(
        ChannelRelease(
            idempotency_key=f"release-{rel.id}",
            correlation_id=flag.correlation_id,
            organization_id=flag.organization_id,
            staffmissive_patient_id=flag.patient_id,
            mapped_patient_id=mapped or flag.patient_id,
            mapped_system="external-patient-channel",
            kind="results",
            release_id=rel.id,
            flag_id=flag.id,
        )
    )
    audit.record(
        db,
        org=flag.organization_id,
        actor=actor_id,
        action="channel.release.attempt",
        rtype="pathway_release",
        rid=rel.id,
    )
    return rel


def _mapped_id(org: str, patient_id: str) -> str | None:
    for (map_org, _sys, source_id), pid in load_identity_map().items():
        if map_org == org and pid == patient_id:
            return source_id
    return None


def release_out(db: Session, cipher: FieldCipher, rel: PathwayRelease, *, include_values: bool) -> dict[str, Any]:
    obs_ids = json.loads(rel.observation_ids)
    observations = []
    if include_values:
        for oid in obs_ids:
            obs = db.get(Observation, oid)
            if obs is None:
                continue
            observations.append(
                {
                    "id": obs.id,
                    "code": obs.code,
                    "display": obs.display,
                    "value": _obs_value(cipher, obs),
                    "unit": obs.unit,
                    "effective_at": obs.effective_at.isoformat(),
                    "label": SYNTHETIC_LABEL,
                }
            )
    return {
        "id": rel.id,
        "patient_id": rel.patient_id,
        "flag_id": rel.flag_id,
        "message": cipher.decrypt(rel.message_ciphertext),
        "observations": observations,
        "education_assignment_ids": json.loads(rel.education_assignment_ids),
        "first_viewed_at": rel.first_viewed_at.isoformat() if rel.first_viewed_at else None,
        "view_count": rel.view_count,
        "correlation_id": rel.correlation_id,
        "channel": rel.channel,
        "label": SYNTHETIC_LABEL,
        "engagement_label": ENGAGEMENT_LABEL,
        "notification": "content_free",
    }


def mark_results_viewed(db: Session, rel: PathwayRelease, actor_id: str) -> PathwayRelease:
    first = rel.first_viewed_at is None
    rel.view_count += 1
    rel.first_viewed_at = rel.first_viewed_at or utcnow()
    audit.record(
        db, org=rel.organization_id, actor=actor_id, action="results.viewed", rtype="pathway_release", rid=rel.id
    )
    if first:
        _engagement_alert(
            db,
            org=rel.organization_id,
            patient_id=rel.patient_id,
            kind="results_first_viewed",
            ref=f"release:{rel.id}",
            detail={"release_id": rel.id, "label": ENGAGEMENT_LABEL, "synthetic": SYNTHETIC_LABEL},
            actor=actor_id,
        )
    return rel


def on_education_opened(db: Session, assignment: ContentAssignment, *, first: bool) -> None:
    if not first or not feature_on(db, assignment.organization_id):
        return
    releases = db.scalars(
        select(PathwayRelease).where(
            PathwayRelease.patient_id == assignment.patient_id,
            PathwayRelease.organization_id == assignment.organization_id,
        )
    ).all()
    for rel in releases:
        ids = json.loads(rel.education_assignment_ids)
        if assignment.id in ids:
            audit.record(
                db,
                org=assignment.organization_id,
                actor=assignment.patient_id,
                action="education.opened",
                rtype="content_assignment",
                rid=assignment.id,
            )
            _engagement_alert(
                db,
                org=assignment.organization_id,
                patient_id=assignment.patient_id,
                kind="content_first_opened",
                ref=f"assignment:{assignment.id}",
                detail={
                    "assignment_id": assignment.id,
                    "release_id": rel.id,
                    "label": ENGAGEMENT_LABEL,
                    "synthetic": SYNTHETIC_LABEL,
                },
                actor=assignment.patient_id,
            )
            return


def _engagement_alert(
    db: Session, *, org: str, patient_id: str, kind: str, ref: str, detail: dict[str, Any], actor: str
) -> None:
    recipients = set(care_team(db, org, patient_id))
    for rid in sorted(recipients):
        person = db.get(Person, rid)
        if person is None or person.role not in REVIEW_ROLES:
            continue
        safety.raise_alert(
            db,
            org=org,
            kind=kind,
            recipient_id=rid,
            ref=ref,
            patient_id=patient_id,
            priority="normal",
            detail=detail,
            actor=actor,
        )


def sweep_unopened(db: Session, now: datetime | None = None) -> int:
    now = now or utcnow()
    proto, _, _ = load_protocol_yaml()
    days = int(proto["engagement"]["open_within_days"])
    raised = 0
    for rel in db.scalars(select(PathwayRelease)).all():
        if not feature_on(db, rel.organization_id):
            continue
        patient = db.get(Person, rel.patient_id)
        if patient is None or not patient.is_active or patient.care_status != "active":
            continue
        if rel.created_at + timedelta(days=days) > now:
            continue
        assignment_ids = json.loads(rel.education_assignment_ids)
        education_unopened = False
        for aid in assignment_ids:
            ca = db.get(ContentAssignment, aid)
            if ca is not None and ca.first_opened_at is None:
                education_unopened = True
                break
        if rel.first_viewed_at is not None and not education_unopened:
            continue
        for rid in care_team(db, rel.organization_id, rel.patient_id):
            person = db.get(Person, rid)
            if person is None or person.role not in REVIEW_ROLES:
                continue
            if safety.raise_alert(
                db,
                org=rel.organization_id,
                kind="pathway_content_unopened",
                recipient_id=rid,
                ref=f"release:{rel.id}",
                patient_id=rel.patient_id,
                priority="normal",
                detail={
                    "release_id": rel.id,
                    "open_within_days": days,
                    "label": SYNTHETIC_LABEL,
                    "engagement_label": ENGAGEMENT_LABEL,
                },
            ):
                raised += 1
    return raised


def patient_in_care(db: Session, org: str, staff_id: str, patient_id: str) -> Person | None:
    pat = org_person(db, org, patient_id, "patient")
    if pat is None or not active_relationship(db, org, staff_id, pat.id):
        return None
    return pat
