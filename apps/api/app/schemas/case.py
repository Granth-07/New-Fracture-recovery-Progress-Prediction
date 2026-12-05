from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.auth import ClinicianSummary

AffectedSide = Literal["left", "right", "bilateral", "unknown"]


class CreateCaseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=2, max_length=150)
    affected_side: AffectedSide = "unknown"
    injury_date: date | None = None
    patient_reported_context: str | None = Field(default=None, max_length=2000)

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Case title must be at least 2 characters.")
        return cleaned

    @field_validator("patient_reported_context")
    @classmethod
    def clean_context(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class AssignClinicianRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clinician_id: str = Field(min_length=1, max_length=36)


class ClinicianCaseReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    affected_side: AffectedSide | None = None
    injury_date: date | None = None
    clinician_confirmed_diagnosis: str | None = Field(default=None, max_length=2000)
    treatment_immobilization: str | None = Field(default=None, max_length=2000)
    restrictions: str | None = Field(default=None, max_length=2000)

    @field_validator("clinician_confirmed_diagnosis", "treatment_immobilization", "restrictions")
    @classmethod
    def clean_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class ScanResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    case_id: str
    original_filename: str
    mime_type: str
    file_size_bytes: int
    width_px: int
    height_px: int
    captured_date: date | None
    notes: str | None
    analysis_status: Literal["unavailable", "queued", "running", "completed", "failed"]
    created_at: datetime
    derivative_url: str
    original_url: str


class CaseResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    patient_id: str
    patient_name: str
    title: str
    affected_side: AffectedSide
    injury_date: date | None
    patient_reported_context: str | None
    clinician_confirmed_diagnosis: str | None
    treatment_immobilization: str | None
    restrictions: str | None
    diagnosis_confirmed_by_id: str | None
    diagnosis_confirmed_at: datetime | None
    assigned_clinician: ClinicianSummary | None
    scans: list[ScanResponse]
    created_at: datetime
    updated_at: datetime
