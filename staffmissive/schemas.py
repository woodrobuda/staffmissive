from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictInt, StringConstraints

from .orgconfig import EMERGENCY_NOTICE, OrgSettings

Id = Annotated[str, StringConstraints(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9._:-]+$")]
IdemKey = Annotated[str, StringConstraints(min_length=8, max_length=120, pattern=r"^[A-Za-z0-9._:-]+$")]
QKey = Annotated[str, StringConstraints(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9_]+$")]
Slug = Annotated[str, StringConstraints(min_length=1, max_length=120, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_max_length=8000)


class AssignmentCreate(Strict):
    patient_id: Id
    idempotency_key: IdemKey
    due_at: AwareDatetime | None = None


class ResponseCreate(Strict):
    answers: dict[QKey, StrictInt] = Field(max_length=100)


class ThreadCreate(Strict):
    patient_id: Id
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=4000)


class MessageCreate(Strict):
    body: str = Field(min_length=1, max_length=4000)
    sensitive: bool = False


class CareRelationshipCreate(Strict):
    provider_id: Id
    patient_id: Id


class QuestionSpec(Strict):
    min: StrictInt = Field(ge=-1000, le=1000)
    max: StrictInt = Field(ge=-1000, le=1000)


class InstrumentVersionCreate(Strict):
    title: str = Field(min_length=1, max_length=200)
    questions: dict[QKey, QuestionSpec] = Field(min_length=1, max_length=100)
    scoring: Literal["phq9", "gad7"] | None = None


class ProgressSave(Strict):
    answers: dict[QKey, StrictInt] = Field(max_length=100)
    last_item: QKey | None = None


class CareStatusUpdate(Strict):
    status: Literal["active", "discharged", "deceased"]


class DeprovisionRequest(Strict):
    successor_id: Id | None = None


class ContentPinCreate(Strict):
    slug: Slug
    revision: int = Field(ge=1, le=1_000_000)


class AssignmentOut(BaseModel):
    id: int
    instrument_id: str
    instrument_version: int
    status: str
    due_at: datetime | None
    idempotent_replay: bool = False


class MessageOut(BaseModel):
    id: int
    sender_id: str
    body: str | None
    created_at: datetime


class ThreadOut(BaseModel):
    id: int
    subject: str
    patient_id: str
    provider_id: str
    created_at: datetime
    emergency_notice: str = EMERGENCY_NOTICE


class OrgConfigAccept(Strict):
    """A new configuration version accepted by a named org officer."""

    settings: OrgSettings
    accepted_by_name: str = Field(min_length=2, max_length=200)
    accepted_by_title: str = Field(min_length=2, max_length=200)
    attestation: Literal[True]
    expected_version: int | None = Field(default=None, ge=0)
