from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

AnalysisJobStatus = Literal["queued", "running", "completed", "failed", "unavailable"]
AnalysisReviewStatus = Literal["pending_clinician_review", "confirmed", "corrected", "rejected"]

AnatomicalRegion = Literal[
    "distal_radius",
    "distal_ulna",
    "carpal",
    "wrist_unspecified",
    "proximal_radius",
    "proximal_ulna",
    "other",
    "unknown",
]
ViewProjection = Literal["pa", "ap", "lateral", "oblique", "other", "unknown"]
AnatomicalSide = Literal["left", "right", "bilateral", "unknown"]
FractureStatus = Literal["fracture_present", "no_fracture", "post_fracture_sequela", "uncertain"]


class ScanAnalysisResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    scan_id: str
    case_id: str
    status: AnalysisJobStatus
    task_name: str
    model_id: str | None
    model_version: str | None
    preprocessing_version: str | None
    localization_status: Literal["unavailable"]
    predicted_label: str | None
    class_scores: dict[str, float] | None
    max_score: float | None
    normalized_entropy: float | None
    is_uncertain: bool
    uncertainty_reason: str | None
    limitations: list[str]
    error_message: str | None
    review_status: AnalysisReviewStatus
    reviewed_by_id: str | None
    reviewed_at: datetime | None
    clinician_override_label: str | None
    clinician_review_notes: str | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None


class ReviewAnalysisRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    review_status: Literal["confirmed", "corrected", "rejected"]
    clinician_override_label: str | None = Field(default=None, max_length=64)
    clinician_review_notes: str | None = Field(default=None, max_length=2000)

    @field_validator("clinician_override_label", "clinician_review_notes")
    @classmethod
    def clean_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class ClinicianAnnotationCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    anatomical_region: AnatomicalRegion
    view_projection: ViewProjection = "unknown"
    anatomical_side: AnatomicalSide = "unknown"
    fracture_status: FractureStatus
    region_label: str = Field(min_length=1, max_length=150)
    bbox_x_min: float | None = Field(default=None, ge=0.0)
    bbox_y_min: float | None = Field(default=None, ge=0.0)
    bbox_x_max: float | None = Field(default=None, ge=0.0)
    bbox_y_max: float | None = Field(default=None, ge=0.0)
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("region_label", "notes")
    @classmethod
    def clean_fields(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @model_validator(mode="after")
    def validate_bbox_completeness(self):
        coords = [self.bbox_x_min, self.bbox_y_min, self.bbox_x_max, self.bbox_y_max]
        provided = [c is not None for c in coords]
        if any(provided) and not all(provided):
            raise ValueError(
                "Provide all four bbox coordinates (x_min, y_min, x_max, y_max) or omit all."
            )
        if all(provided):
            assert self.bbox_x_min is not None and self.bbox_x_max is not None
            assert self.bbox_y_min is not None and self.bbox_y_max is not None
            if self.bbox_x_min >= self.bbox_x_max or self.bbox_y_min >= self.bbox_y_max:
                raise ValueError("Bounding box must satisfy x_min < x_max and y_min < y_max.")
        return self


class ClinicianAnnotationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)

    id: str
    scan_id: str
    case_id: str
    reviewer_id: str | None
    reviewer_name: str
    reviewer_role: str
    annotation_source: Literal["clinician_entered"]
    coordinate_convention: Literal["top_left_pixel_xy"]
    image_width_px: int
    image_height_px: int
    anatomical_region: AnatomicalRegion
    view_projection: ViewProjection
    anatomical_side: AnatomicalSide
    fracture_status: FractureStatus
    region_label: str
    bbox_x_min: float | None
    bbox_y_min: float | None
    bbox_x_max: float | None
    bbox_y_max: float | None
    notes: str | None
    created_at: datetime
