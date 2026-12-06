from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.timezone import validate_iana_timezone

PlanStatus = Literal[
    "draft",
    "approved",
    "active",
    "needs_clarification",
    "ready_from_prescription",
    "paused",
    "completed",
    "superseded",
]
TodayAvailability = Literal[
    "active",
    "ready_from_prescription",
    "needs_clarification",
    "paused",
    "expired",
    "scheduled",
    "awaiting_approval",
    "awaiting_activation",
    "no_active_plan",
]
PatientWorkflowState = Literal[
    "instructions_needed",
    "needs_clarification",
    "ready_from_prescription",
    "scheduled",
    "paused",
    "completed",
    "superseded",
    "clinician_active",
    "clinician_pending",
]
PlanSource = Literal[
    "clinician_approved", "recorded_prescription", "demo_prescription", "draft_template"
]
SourceVerificationStatus = Literal[
    "clinician_verified", "patient_reported", "synthetic_demo", "unverified"
]
PrescriptionClearanceStatus = Literal[
    "cleared_to_start", "conditional_unmet", "immobilized_no_movement", "unclear"
]
PrescriptionDocumentClassification = Literal[
    "rehabilitation_prescription", "xray_report_only", "unclear", "manual_entry", "demo_sample"
]
PrescribedSide = Literal["left", "right", "bilateral", "unknown"]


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


class PrescriptionSourceReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str
    extracted_value: str
    page: int | None = None
    line_snippet: str
    polarity: Literal["affirmative", "negated", "conditional", "historical", "neutral"] | None = (
        None
    )


class PrescribedExerciseEntryInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    raw_name: str = Field(min_length=1, max_length=200)
    catalog_exercise_id: str | None = Field(default=None, max_length=36)
    sets: int | None = Field(default=None, ge=1, le=20)
    reps_per_set: int | None = Field(default=None, ge=1, le=100)
    hold_seconds: int | None = Field(default=None, ge=0, le=120)
    frequency_per_day: int | None = Field(default=None, ge=1, le=10)
    target_rom_deg: float | None = Field(default=None, ge=0.0, le=180.0)
    notes: str | None = Field(default=None, max_length=1000)

    @field_validator("raw_name", "notes")
    @classmethod
    def clean_entry_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class PrescribedExerciseEntryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    raw_name: str
    catalog_exercise_id: str | None = None
    exercise_slug: str | None = None
    exercise_name: str | None = None
    tracking_support_status: Literal["supported", "unavailable"] | None = None
    mapping_status: Literal["mapped", "ambiguous", "unmapped_excluded"]
    mapping_reason: str
    sets: int | None = None
    reps_per_set: int | None = None
    hold_seconds: int | None = None
    frequency_per_day: int | None = None
    target_rom_deg: float | None = None
    notes: str | None = None


class PrescriptionReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prescribing_professional: str | None = Field(default=None, max_length=150)
    prescription_date: date | None = None
    prescribed_side: PrescribedSide | None = None
    clearance_status: PrescriptionClearanceStatus = "unclear"
    start_date: date | None = None
    end_date: date | None = None
    review_date: date | None = None
    schedule_timezone: str | None = Field(default=None, min_length=1, max_length=64)
    start_condition: str | None = Field(default=None, max_length=1000)
    immobilization_status: str | None = Field(default=None, max_length=1000)
    permitted_rom_min_deg: float | None = Field(default=None, ge=-90.0, le=180.0)
    permitted_rom_max_deg: float | None = Field(default=None, ge=-90.0, le=180.0)
    restrictions: str | None = Field(default=None, max_length=2000)
    stop_instructions: str | None = Field(default=None, max_length=2000)
    exercises: list[PrescribedExerciseEntryInput] = Field(default_factory=list, max_length=20)
    organize_plan: bool = True
    confirm_replace_existing: bool = False
    confirm_replace_paused: bool = False

    @field_validator(
        "prescribing_professional",
        "start_condition",
        "immobilization_status",
        "restrictions",
        "stop_instructions",
    )
    @classmethod
    def clean_optional_strings(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("schedule_timezone")
    @classmethod
    def clean_rx_timezone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_iana_timezone(value)


class PrescriptionSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    source_kind: str
    source_verification_status: SourceVerificationStatus
    prescribing_professional: str | None
    prescription_date: date | None
    prescribed_side: str | None
    clearance_status: PrescriptionClearanceStatus
    document_classification: PrescriptionDocumentClassification
    original_filename: str | None
    document_url: str | None
    reviewed_by_name: str | None
    reviewed_at: datetime | None
    catalog_mapping_version: str
    is_demo_sample: bool = False


class PrescriptionRevisionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    prescription_id: str
    revision_number: int
    event_type: str
    changed_by_user_id: str | None
    changed_by_name: str | None
    changed_by_role: str | None
    source_verification_status: SourceVerificationStatus
    changed_fields: list[str]
    reviewed_snapshot: dict
    created_at: datetime


class PlanReplacementReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requires_confirmation: bool
    existing_plan_id: str | None = None
    existing_plan_version: int | None = None
    existing_plan_status: PlanStatus | None = None
    existing_plan_source: PlanSource | None = None
    existing_status_reason: str | None = None
    paused_due_to_contraindication: bool = False
    message: str
    summary_differences: list[str] = Field(default_factory=list)


class PrescriptionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    case_id: str
    uploaded_by_id: str | None
    source_kind: str
    source_verification_status: SourceVerificationStatus
    original_filename: str | None
    mime_type: str | None
    file_size_bytes: int | None
    document_url: str | None
    extraction_status: str
    document_classification: PrescriptionDocumentClassification
    raw_extracted_text: str | None
    original_extracted_fields: dict | None
    source_references: list[PrescriptionSourceReference]
    revisions: list[PrescriptionRevisionResponse] = Field(default_factory=list)
    extraction_notes: str | None
    prescribing_professional: str | None
    prescription_date: date | None
    prescribed_side: str | None
    clearance_status: PrescriptionClearanceStatus
    start_date: date | None
    end_date: date | None
    review_date: date | None
    start_condition: str | None
    immobilization_status: str | None
    permitted_rom_min_deg: float | None
    permitted_rom_max_deg: float | None
    restrictions: str | None
    stop_instructions: str | None
    exercises: list[PrescribedExerciseEntryResponse]
    clarification_needed_reasons: list[str]
    catalog_mapping_version: str
    reviewed_by_user_id: str | None
    reviewed_by_name: str | None
    reviewed_at: datetime | None
    is_demo_sample: bool = False
    plan_id: str | None = None
    plan_status: PlanStatus | None = None
    created_at: datetime
    updated_at: datetime


class EducationalResourceItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic: str
    summary: str
    source_basis: str
    disclaimer: str


class ExercisePlanResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    case_id: str
    version_number: int
    status: PlanStatus
    plan_source: PlanSource = "clinician_approved"
    prescription_id: str | None = None
    source_verification_status: SourceVerificationStatus = "clinician_verified"
    prescription_date: date | None = None
    reviewed_by_user_id: str | None = None
    reviewed_at: datetime | None = None
    catalog_mapping_version: str | None = None
    clarification_reasons: list[str] = Field(default_factory=list)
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
    patient_workflow_state: PatientWorkflowState = "instructions_needed"
    message: str
    clarification_reasons: list[str] = Field(default_factory=list)
    pending_clarification_plan: ExercisePlanResponse | None = None
    pending_clarification_reasons: list[str] = Field(default_factory=list)
    prescription: PrescriptionSummary | None = None
    educational_context: list[EducationalResourceItem] = Field(default_factory=list)
    plan: ExercisePlanResponse | None
    exercises: list[PlanExerciseResponse]


class PrescriptionWithPlanResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prescription: PrescriptionResponse
    plan: ExercisePlanResponse | None
    replacement_review: PlanReplacementReview | None = None


class DemoStartResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: str
    email: str
    full_name: str
    role: Literal["patient"]
    timezone: str
    is_demo_account: bool
    csrf_token: str
    expires_at: datetime
    case_id: str
    prescription_id: str
    plan_id: str
