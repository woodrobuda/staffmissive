"""Rule-based staff pre-send warnings. Advisory only: they never block a send and involve no AI."""

from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Person

SENSITIVE_TERMS = (
    "hiv",
    "std",
    "sti",
    "pregnan",
    "abortion",
    "contracept",
    "substance use",
    "opioid",
    "alcohol use",
    "methadone",
    "buprenorphine",
    "suicid",
    "self-harm",
    "depress",
    "psychiatr",
    "gender-affirming",
    "domestic violence",
    "sexual assault",
)

HARM_TERMS = (
    "hurt",
    "harm",
    "injur",
    "abuse",
    "unsafe",
    "neglect",
    "assault",
    "wrong medication",
    "wrong dose",
    "fell",
    "mistake",
    "error",
)


def _contains(text: str, terms: tuple[str, ...]) -> list[str]:
    low = text.lower()
    return sorted({t for t in terms if re.search(r"\b" + re.escape(t), low)})


def warnings(
    db: Session, *, org: str, thread_patient_id: str, body: str, labeled_sensitive: bool
) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    others = db.scalars(
        select(Person.id).where(Person.organization_id == org, Person.role == "patient", Person.id != thread_patient_id)
    ).all()
    low = body.lower()
    if any(re.search(r"(?<![\w-])" + re.escape(pid.lower()) + r"(?![\w-])", low) for pid in others):
        out.append(
            {
                "rule": "other_patient_reference",
                "message": "This message appears to mention another patient. Check before sending.",
            }
        )
    if not labeled_sensitive and _contains(body, SENSITIVE_TERMS):
        out.append(
            {
                "rule": "unlabeled_sensitive_content",
                "message": "This message may contain sensitive information but is not labeled sensitive. "
                "Proxies may be able to see unlabeled messages.",
            }
        )
    return out


def harm_flag(text: str) -> bool:
    return bool(_contains(text, HARM_TERMS))
