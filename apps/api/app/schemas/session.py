from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

AnatomicalSide = Literal["left", "right"]
SessionInputSource = Literal["live_webcam", "recorded_replay"]
SessionStatus = Literal["in_progress", "completed", "aborted"]
FlagSeverity = Literal["info", "warning", "attention"]
FlagStatus = Literal["open", "acknowledged", "resolved"]
RepComplianceStatus = Literal["verified_within_rom", "verified_outside_rom", "unverified"]


class SessionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str = Field(min_length=1, max_length=36)
    plan_id: str = Field(min_length=1, max_length=36)
    plan_version_number: int | None = Field(default=None, ge=1)
    plan_exercise_id: str = Field(min_length=1, max_length=36)
    exercise_id: str | None = Field(default=None, min_length=1, max_length=36)
    affected_side: AnatomicalSide
    capture_protocol: Literal["side_on_sagittal_v1"] = "side_on_sagittal_v1"
    input_source: SessionInputSource = "live_webcam"
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=64)


class LandmarkPointInput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    # MediaPipe Pose can extrapolate off-frame lower-body landmarks beyond [0, 1];
    # wrist_features.py enforces strict [-0.08, 1.08] bounds on tracked arm/hand joints.
    x: float = Field(ge=-10.0, le=10.0)
    y: float = Field(ge=-10.0, le=10.0)
    z: float | None = Field(default=None, ge=-10.0, le=10.0)
    visibility: float | None = Field(default=None, ge=0.0, le=1.0)
    presence: float | None = Field(default=None, ge=0.0, le=1.0)


class SequenceUploadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    capture_protocol: Literal["side_on_sagittal_v1"] = "side_on_sagittal_v1"
    preprocessing_version: Literal["wrist_sagittal_iso_v1"] = "wrist_sagittal_iso_v1"
    angle_unit: Literal["degrees"] = "degrees"
    coordinate_convention: Literal["isotropic_normalized_image_xy"] = (
        "isotropic_normalized_image_xy"
    )
    frame_width_px: int = Field(ge=64, le=4096)
    frame_height_px: int = Field(ge=64, le=4096)
    input_mirrored: bool = False
    neutral_baseline_deg: float | None = Field(default=None, ge=-180.0, le=180.0)
    timestamps_ms: list[int] = Field(min_length=1, max_length=7200)
    valid_mask: list[bool] = Field(min_length=1, max_length=7200)
    pose_landmarks: list[list[LandmarkPointInput] | None] = Field(min_length=1, max_length=7200)
    hand_landmarks_list: list[list[list[LandmarkPointInput]]] = Field(min_length=1, max_length=7200)

    @model_validator(mode="after")
    def validate_dimensions_and_timestamps(self):
        n = len(self.timestamps_ms)
        if not (
            len(self.valid_mask) == n
            and len(self.pose_landmarks) == n
            and len(self.hand_landmarks_list) == n
        ):
            raise ValueError(
                "timestamps_ms, valid_mask, pose_landmarks, and hand_landmarks_list "
                "must have equal length."
            )

        prev_ts = -1
        for i, ts in enumerate(self.timestamps_ms):
            if ts < 0 or ts <= prev_ts:
                raise ValueError(
                    f"timestamps_ms must be non-negative and strictly increasing (index {i})."
                )
            prev_ts = ts

            pose = self.pose_landmarks[i]
            if pose is not None and len(pose) != 33:
                raise ValueError(
                    f"Pose landmarks must have length 33 when present (index {i} had {len(pose)})."
                )
            hands = self.hand_landmarks_list[i]
            if len(hands) > 2:
                raise ValueError(f"At most 2 hand detections per frame allowed (index {i}).")
            for h in hands:
                if len(h) != 21:
                    raise ValueError(
                        f"Each hand detection must have length 21 (index {i} had {len(h)})."
                    )
        return self


class RepEventInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rep_index: int = Field(ge=1, le=500)
    started_ms: int = Field(ge=0)
    ended_ms: int = Field(ge=0)
    peak_flexion_deg: float | None = Field(default=None, ge=-180.0, le=180.0)
    peak_extension_deg: float | None = Field(default=None, ge=-180.0, le=180.0)
    within_clinician_rom: bool = True

    @model_validator(mode="after")
    def validate_times(self):
        if self.ended_ms < self.started_ms:
            raise ValueError("Rep event ended_ms must be >= started_ms.")
        return self


class SessionCompleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    completed_reps: int = Field(ge=0, le=500)
    measured_rom_min_deg: float | None = Field(default=None, ge=-180.0, le=180.0)
    measured_rom_max_deg: float | None = Field(default=None, ge=-180.0, le=180.0)
    calibration_neutral_deg: float | None = Field(default=None, ge=-180.0, le=180.0)
    calibration_std_deg: float | None = Field(default=None, ge=0.0, le=45.0)
    patient_pain_score: int = Field(ge=0, le=10)
    patient_pain_notes: str | None = Field(default=None, max_length=1000)
    stopped_early: bool = False
    stop_reason: str | None = Field(default=None, max_length=1000)
    rep_events: list[RepEventInput] = Field(default_factory=list, max_length=500)

    @field_validator("patient_pain_notes", "stop_reason")
    @classmethod
    def clean_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @model_validator(mode="after")
    def validate_rom_range(self):
        if (
            self.measured_rom_min_deg is not None
            and self.measured_rom_max_deg is not None
            and self.measured_rom_max_deg < self.measured_rom_min_deg
        ):
            raise ValueError("measured_rom_max_deg must be >= measured_rom_min_deg.")
        if self.rep_events:
            if len(self.rep_events) > self.completed_reps:
                raise ValueError("rep_events count cannot exceed completed_reps.")
            seen_indices: set[int] = set()
            for evt in self.rep_events:
                if evt.rep_index in seen_indices:
                    raise ValueError(f"Duplicate rep_index {evt.rep_index} in rep_events.")
                seen_indices.add(evt.rep_index)
                if evt.rep_index > self.completed_reps:
                    raise ValueError(
                        f"rep_index {evt.rep_index} cannot exceed "
                        f"completed_reps ({self.completed_reps})."
                    )
        return self


class RepEventResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)

    id: str
    rep_index: int
    started_ms: int
    ended_ms: int
    duration_ms: int
    peak_flexion_deg: float | None
    peak_extension_deg: float | None
    rom_span_deg: float | None
    within_clinician_rom: bool
    compliance_status: RepComplianceStatus = "unverified"


class ClinicianFlagResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)

    id: str
    case_id: str
    session_id: str
    flag_code: str
    severity: FlagSeverity
    title: str
    evidence_summary: str
    policy_rule: str
    status: FlagStatus
    reviewed_by_id: str | None
    reviewed_at: datetime | None
    clinician_notes: str | None
    created_at: datetime


class FlagReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["acknowledged", "resolved"]
    clinician_notes: str | None = Field(default=None, max_length=1000)

    @field_validator("clinician_notes")
    @classmethod
    def clean_notes(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class MovementModelPredictionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    job_id: str
    task_name: str
    model_name: str
    model_version: str
    preprocessing_version: str
    onnx_sha256: str | None
    status: Literal["completed", "failed", "unavailable"]
    predicted_label: str | None
    class_scores: dict[str, float]
    max_score: float | None
    latency_ms: float | None
    limitations: list[str]
    error_message: str | None
    created_at: datetime


class MovementInferenceJobResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    session_id: str
    status: Literal["queued", "running", "completed", "failed", "unavailable"]
    registry_version: str | None
    preprocessing_version: str | None
    timeout_seconds: float
    error_message: str | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    predictions: list[MovementModelPredictionResponse] = Field(default_factory=list)


class InferenceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    idempotency_key: str | None = Field(default=None, min_length=1, max_length=64)


class ExerciseSessionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    case_id: str
    patient_id: str
    plan_id: str
    plan_version_number: int
    plan_exercise_id: str
    exercise_id: str
    exercise_slug: str
    exercise_name: str
    affected_side: AnatomicalSide
    capture_protocol: str
    preprocessing_version: str
    input_source: SessionInputSource
    is_demo_session: bool = False
    status: SessionStatus
    started_at: datetime
    completed_at: datetime | None
    duration_seconds: float | None
    frame_count: int
    valid_frame_count: int
    dropped_frame_count: int
    tracking_completeness_ratio: float | None
    tracking_quality_score: float | None
    is_valid_comparable: bool
    comparability_note: str | None
    calibration_neutral_deg: float | None
    calibration_std_deg: float | None
    completed_reps: int
    compliant_reps: int = 0
    out_of_range_reps: int = 0
    unverified_reps: int = 0
    prescribed_reps: int
    adherence_ratio: float | None
    measured_rom_min_deg: float | None
    measured_rom_max_deg: float | None
    measured_rom_span_deg: float | None
    patient_pain_score: int | None
    patient_pain_notes: str | None
    stopped_early: bool
    stop_reason: str | None
    analysis_status: str
    analysis_feature_version: str | None
    movement_model_status: str
    analyzed_at: datetime | None
    rep_events: list[RepEventResponse]
    flags: list[ClinicianFlagResponse]
    latest_inference_job: MovementInferenceJobResponse | None = None
    model_predictions: list[MovementModelPredictionResponse] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class TrendBaselineSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_ids: list[str]
    session_count: int
    mean_rom_span_deg: float
    mean_rom_min_deg: float | None
    mean_rom_max_deg: float | None
    mean_pain_score: float
    mean_adherence_ratio: float


class TrendMeasurementChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    latest_session_id: str
    rom_span_change_deg: float
    pain_score_change: float
    adherence_ratio_change: float
    rom_uncertainty_deg: float
    descriptive_rom_change: Literal[
        "within_measurement_uncertainty",
        "measured_rom_increase",
        "measured_rom_decrease",
    ]
    change_rule_explanation: str


class CaseFunctionalTrendResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str
    case_title: str
    exercise_id: str | None
    exercise_name: str | None
    affected_side: str
    capture_protocol: str
    total_completed_sessions: int
    comparable_session_count: int
    excluded_session_count: int
    baseline_required_sessions: int
    baseline_status: Literal["established", "insufficient_baseline_data"]
    baseline: TrendBaselineSummary | None
    latest_change: TrendMeasurementChange | None
    comparable_sessions: list[ExerciseSessionResponse]
    excluded_sessions: list[ExerciseSessionResponse]
    open_flags_count: int
    clinical_notice: str
    outcome_forecasting_status: Literal["unavailable"] = "unavailable"
