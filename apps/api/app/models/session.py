from datetime import datetime
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base
from app.models.user import utcnow


class ExerciseSession(Base):
    __tablename__ = "exercise_sessions"
    __table_args__ = (
        UniqueConstraint("patient_id", "case_id", "idempotency_key", name="uq_session_idempotency"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    case_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("wrist_cases.id", ondelete="CASCADE"), index=True, nullable=False
    )
    patient_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    plan_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("exercise_plans.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    plan_version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    plan_exercise_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("plan_exercises.id", ondelete="RESTRICT"), nullable=False
    )
    exercise_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("exercises.id", ondelete="RESTRICT"), index=True, nullable=False
    )

    affected_side: Mapped[str] = mapped_column(String(16), nullable=False)
    capture_protocol: Mapped[str] = mapped_column(
        String(64), nullable=False, default="side_on_sagittal_v1"
    )
    preprocessing_version: Mapped[str] = mapped_column(
        String(64), nullable=False, default="wrist_sagittal_iso_v1"
    )
    input_source: Mapped[str] = mapped_column(String(32), nullable=False, default="live_webcam")
    is_demo_session: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="in_progress")
    idempotency_key: Mapped[str | None] = mapped_column(String(64), nullable=True)

    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Sequence provenance (raw video is never retained by default)
    sequence_rel_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sequence_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    frame_width_px: Mapped[int | None] = mapped_column(Integer, nullable=True)
    frame_height_px: Mapped[int | None] = mapped_column(Integer, nullable=True)
    frame_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    valid_frame_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    dropped_frame_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tracking_completeness_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    tracking_quality_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_valid_comparable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    comparability_note: Mapped[str | None] = mapped_column(String(255), nullable=True)

    calibration_neutral_deg: Mapped[float | None] = mapped_column(Float, nullable=True)
    calibration_std_deg: Mapped[float | None] = mapped_column(Float, nullable=True)

    completed_reps: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    prescribed_reps: Mapped[int] = mapped_column(Integer, nullable=False)
    adherence_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)

    measured_rom_min_deg: Mapped[float | None] = mapped_column(Float, nullable=True)
    measured_rom_max_deg: Mapped[float | None] = mapped_column(Float, nullable=True)
    measured_rom_span_deg: Mapped[float | None] = mapped_column(Float, nullable=True)

    patient_pain_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    patient_pain_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    stopped_early: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    stop_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    analysis_status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    analysis_feature_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    movement_model_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="unavailable"
    )
    analysis_summary_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    analyzed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    rep_events: Mapped[list["SessionRepEvent"]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="SessionRepEvent.rep_index.asc()",
    )
    flags: Mapped[list["ClinicianReviewFlag"]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="ClinicianReviewFlag.created_at.desc()",
    )
    inference_jobs: Mapped[list["MovementInferenceJob"]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="MovementInferenceJob.created_at.desc()",
    )
    model_predictions: Mapped[list["MovementModelPrediction"]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="MovementModelPrediction.created_at.desc()",
    )


class SessionRepEvent(Base):
    __tablename__ = "session_rep_events"
    __table_args__ = (UniqueConstraint("session_id", "rep_index", name="uq_session_rep_index"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    session_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("exercise_sessions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    rep_index: Mapped[int] = mapped_column(Integer, nullable=False)
    started_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    ended_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    peak_flexion_deg: Mapped[float | None] = mapped_column(Float, nullable=True)
    peak_extension_deg: Mapped[float | None] = mapped_column(Float, nullable=True)
    rom_span_deg: Mapped[float | None] = mapped_column(Float, nullable=True)
    within_clinician_rom: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    session: Mapped[ExerciseSession] = relationship(back_populates="rep_events")


class ClinicianReviewFlag(Base):
    __tablename__ = "clinician_review_flags"
    __table_args__ = (UniqueConstraint("session_id", "flag_code", name="uq_session_flag_code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    case_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("wrist_cases.id", ondelete="CASCADE"), index=True, nullable=False
    )
    session_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("exercise_sessions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    flag_code: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(24), nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    evidence_summary: Mapped[str] = mapped_column(Text, nullable=False)
    policy_rule: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="open")

    reviewed_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    clinician_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    session: Mapped[ExerciseSession] = relationship(back_populates="flags")


class MovementInferenceJob(Base):
    __tablename__ = "movement_inference_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    session_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("exercise_sessions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    requested_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    idempotency_key: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    registry_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    preprocessing_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    timeout_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=15.0)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    worker_claim_token: Mapped[str | None] = mapped_column(String(36), nullable=True)
    attempt_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    session: Mapped[ExerciseSession] = relationship(back_populates="inference_jobs")
    predictions: Mapped[list["MovementModelPrediction"]] = relationship(
        back_populates="job",
        cascade="all, delete-orphan",
        order_by=(
            "MovementModelPrediction.task_name.asc(), MovementModelPrediction.model_name.asc()"
        ),
    )


class MovementModelPrediction(Base):
    __tablename__ = "movement_model_predictions"
    __table_args__ = (
        UniqueConstraint("job_id", "task_name", "model_name", name="uq_job_task_model_prediction"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    job_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("movement_inference_jobs.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    session_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("exercise_sessions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    task_name: Mapped[str] = mapped_column(String(64), nullable=False)
    model_name: Mapped[str] = mapped_column(String(64), nullable=False)
    model_version: Mapped[str] = mapped_column(String(64), nullable=False)
    preprocessing_version: Mapped[str] = mapped_column(String(64), nullable=False)
    onnx_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="completed")
    predicted_label: Mapped[str | None] = mapped_column(String(64), nullable=True)
    class_scores_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    max_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    latency_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    limitations_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    job: Mapped[MovementInferenceJob] = relationship(back_populates="predictions")
    session: Mapped[ExerciseSession] = relationship(back_populates="model_predictions")
