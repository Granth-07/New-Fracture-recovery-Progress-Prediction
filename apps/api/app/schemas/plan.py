from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.timezone import validate_iana_timezone

PlanStatus = Literal["draft", "approved", "active", "paused", "completed", "superseded"]
TodayAvailability = Literal[
    "active",
    "paused",
    "expired",
    "scheduled",
    "awaiting_approval",
    "awaiting_activation",
    "no_active_plan",
]


class ExerciseCatalogResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)

    id: str
    slug: str
    name: str
    anatomical_region: str
    description: str
    instructions: str
    camera_positioning: str
    tracking_support_status: Literal["supported", "unavailable"]
    source: str
    clinical_review_status: str


class PlanExerciseInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exercise_id: str = Field(min_length=1, max_length=36)
    sets: int = Field(ge=1, le=20)
    reps_per_set: int = Field(ge=1, le=100)
    hold_seconds: int = Field(default=0, ge=0, le=60)
    frequency_per_day: int = Field(default=1, ge=1, le=10)
    target_rom_deg: float | None = Field(default=None, ge=0.0, le=180.0)
    clinician_notes: str | None = Field(default=None, max_length=1000)

    @field_validator("clinician_notes")
    @classmethod
    def clean_notes(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class PlanCreateOrUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    effective_start_date: date | None = None
    effective_end_date: date | None = None
    review_date: date | None = None
    schedule_timezone: str | None = Field(default=None, min_length=1, max_length=64)
    permitted_rom_min_deg: float | None = Field(default=None, ge=-90.0, le=180.0)
    permitted_rom_max_deg: float | None = Field(default=None, ge=-90.0, le=180.0)
    restrictions: str | None = Field(default=None, max_length=2000)
    stop_instructions: str | None = Field(default=None, max_length=2000)
    clinical_notes: str | None = Field(default=None, max_length=2000)
    flag_pain_threshold: int = Field(default=6, ge=1, le=10)
    flag_completeness_min: float = Field(default=0.7, ge=0.1, le=1.0)
    flag_rom_drop_deg: float = Field(default=10.0, ge=5.0, le=90.0)
    exercises: list[PlanExerciseInput] = Field(min_length=1, max_length=20)

    @field_validator("restrictions", "stop_instructions", "clinical_notes")
    @classmethod
    def clean_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("schedule_timezone")
    @classmethod
    def clean_timezone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_iana_timezone(value)

    @model_validator(mode="after")
    def validate_ranges(self):
        if (
            self.effective_start_date is not None
            and self.effective_end_date is not None
            and self.effective_end_date < self.effective_start_date
        ):
            raise ValueError("effective_end_date must be on or after effective_start_date.")
        if (
            self.permitted_rom_min_deg is not None
            and self.permitted_rom_max_deg is not None
            and self.permitted_rom_min_deg >= self.permitted_rom_max_deg
        ):
            raise ValueError("permitted_rom_min_deg must be less than permitted_rom_max_deg.")
        return self


class ApprovePlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    activate_immediately: bool = False


class PlanStatusActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=1000)

    @field_validator("reason")
    @classmethod
    def clean_reason(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class PlanExerciseResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    exercise_id: str
    exercise_slug: str
    exercise_name: str
    tracking_support_status: Literal["supported", "unavailable"]
    instructions: str
    camera_positioning: str
    sort_order: int
    sets: int
    reps_per_set: int
    hold_seconds: int
    frequency_per_day: int
    target_rom_deg: float | None
    clinician_notes: str | None


class ExercisePlanResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    case_id: str
    version_number: int
    status: PlanStatus
    created_by_id: str | None
    clinician_id: str | None
    clinician_name: str | None
    approved_by_id: str | None
    approved_at: datetime | None
    activated_at: datetime | None
    effective_start_date: date | None
    effective_end_date: date | None
    review_date: date | None
    schedule_timezone: str
    permitted_rom_min_deg: float | None
    permitted_rom_max_deg: float | None
    restrictions: str | None
    stop_instructions: str | None
    clinical_notes: str | None
    status_reason: str | None
    flag_pain_threshold: int
    flag_completeness_min: float
    flag_rom_drop_deg: float
    supersedes_plan_id: str | None
    exercises: list[PlanExerciseResponse]
    created_at: datetime
    updated_at: datetime


class TodayExercisesResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str
    case_title: str
    affected_side: str
    as_of_date: date
    schedule_timezone: str
    availability: TodayAvailability
    message: str
    plan: ExercisePlanResponse | None
    exercises: list[PlanExerciseResponse]
