"""Outbound patient-channel adapter.

Staffmissive is the first patient channel. An optional external channel (for example a later
visit-record app) can receive a released pathway item through this interface. The adapter is
disabled by default and never makes a live network call in this slice. A stub records the
payload so tests can assert the JSON contract.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

SYNTHETIC_LABEL = "Synthetic demonstration, not clinical decision support"
CONTENT_FREE_NOTICE = "You have an update waiting in your care app."
CONTRACT_VERSION = "patient-channel-release-1"


@dataclass(frozen=True)
class ChannelRelease:
    """JSON contract for a later external patient channel. Identifiers and types only in the notice."""

    idempotency_key: str
    correlation_id: str
    organization_id: str
    staffmissive_patient_id: str
    mapped_patient_id: str
    mapped_system: str
    kind: str
    release_id: int
    flag_id: int
    notification_template: str = "care_update"
    notification_text: str = CONTENT_FREE_NOTICE
    synthetic: bool = True
    label: str = SYNTHETIC_LABEL
    contract: str = CONTRACT_VERSION

    def as_json(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            "idempotency_key": self.idempotency_key,
            "correlation_id": self.correlation_id,
            "organization_id": self.organization_id,
            "patient_ref": {"system": "staffmissive", "id": self.staffmissive_patient_id},
            "mapped_patient_ref": {"system": self.mapped_system, "id": self.mapped_patient_id},
            "kind": self.kind,
            "release_id": self.release_id,
            "flag_id": self.flag_id,
            "notification": {
                "kind": "content_free",
                "template": self.notification_template,
                "text": self.notification_text,
            },
            "auth": {"scheme": "service_credential", "header": "Authorization"},
            "synthetic": self.synthetic,
            "label": self.label,
        }


class PatientChannelAdapter(Protocol):
    def deliver(self, item: ChannelRelease) -> dict[str, Any]: ...


@dataclass
class DisabledChannelAdapter:
    """Default: external delivery is off. Staffmissive remains the patient channel."""

    def deliver(self, item: ChannelRelease) -> dict[str, Any]:
        return {"delivered": False, "reason": "external_channel_disabled", "idempotency_key": item.idempotency_key}


@dataclass
class StubExternalChannelAdapter:
    """Test double / local stub. Records payloads. Does not open a network connection."""

    credential_configured: bool = False
    calls: list[dict[str, Any]] = field(default_factory=list)
    seen_keys: set[str] = field(default_factory=set)

    def deliver(self, item: ChannelRelease) -> dict[str, Any]:
        payload = item.as_json()
        replay = item.idempotency_key in self.seen_keys
        if not replay:
            self.seen_keys.add(item.idempotency_key)
            self.calls.append(payload)
        return {
            "delivered": True,
            "stub": True,
            "live_call": False,
            "idempotent_replay": replay,
            "credential_configured": self.credential_configured,
            "idempotency_key": item.idempotency_key,
        }


def adapter_from_settings(*, enabled: bool, credential: str) -> PatientChannelAdapter:
    if not enabled:
        return DisabledChannelAdapter()
    return StubExternalChannelAdapter(credential_configured=bool(credential))
