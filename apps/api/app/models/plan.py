from datetime import date, datetime
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    Date,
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


class Exercise(Base):
    __tablename__ = "exercises"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    slug: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    anatomical_region: Mapped[str] = mapped_column(String(32), nullable=False, default="wrist")
    description: Mapped[str] = mapped_column(Text, nullable=False)
    instructions: Mapped[str] = mapped_column(Text, nullable=False)
    camera_positioning: Mapped[str] = mapped_column(Text, nullable=False)
    tracking_support_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="unavailable"
    )
    source: Mapped[str] = mapped_column(String(255), nullable=False)
    clinical_review_status: Mapped[str] = mapped_column(
        String(64), nullable=False, default="clinician_reviewed_template"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class ExercisePlan(Base):
    __tablename__ = "exercise_plans"
    __table_args__ = (UniqueConstraint("case_id", "version_number", name="uq_case_plan_version"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    case_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("wrist_cases.id", ondelete="CASCADE"), index=True, nullable=False
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")

    created_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    clinician_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    approved_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    effective_start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    effective_end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    review_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    schedule_timezone: Mapped[str] = mapped_column(
        String(64), nullable=False, default="UTC", server_default="UTC"
    )

    permitted_rom_min_deg: Mapped[float | None] = mapped_column(Float, nullable=True)
    permitted_rom_max_deg: Mapped[float | None] = mapped_column(Float, nullable=True)
    restrictions: Mapped[str | None] = mapped_column(Text, nullable=True)
    stop_instructions: Mapped[str | None] = mapped_column(Text, nullable=True)
    clinical_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    flag_pain_threshold: Mapped[int] = mapped_column(
        Integer, nullable=False, default=6, server_default="6"
    )
    flag_completeness_min: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.7, server_default="0.7"
    )
    flag_rom_drop_deg: Mapped[float] = mapped_column(
        Float, nullable=False, default=10.0, server_default="10.0"
    )

    plan_source: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="clinician_approved",
        server_default="clinician_approved",
    )
    prescription_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("rehabilitation_prescriptions.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    source_verification_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="clinician_verified",
        server_default="clinician_verified",
    )
    prescription_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    reviewed_by_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    catalog_mapping_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    clarification_reasons_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    supersedes_plan_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("exercise_plans.id", ondelete="SET NULL"), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    items: Mapped[list["PlanExercise"]] = relationship(
        back_populates="plan",
        cascade="all, delete-orphan",
        order_by="PlanExercise.sort_order.asc()",
    )


class RehabilitationPrescription(Base):
    __tablename__ = "rehabilitation_prescriptions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    case_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("wrist_cases.id", ondelete="CASCADE"), index=True, nullable=False
    )
    uploaded_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    source_kind: Mapped[str] = mapped_column(String(32), nullable=False, default="manual_entry")
    source_verification_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="patient_reported"
    )

    # Private source document metadata (optional for manual entry)
    original_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    document_rel_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    mime_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    file_size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sha256_hex: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # Extraction audit & immutable extracted baseline
    extraction_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="manual_entry"
    )
    document_classification: Mapped[str] = mapped_column(
        String(64), nullable=False, default="manual_entry"
    )
    raw_extracted_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    original_extracted_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_references_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    extraction_notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Patient-reviewed / transcribed instructions
    prescribing_professional: Mapped[str | None] = mapped_column(String(150), nullable=True)
    prescription_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    prescribed_side: Mapped[str | None] = mapped_column(String(16), nullable=True)
    clearance_status: Mapped[str] = mapped_column(String(32), nullable=False, default="unclear")
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    review_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    start_condition: Mapped[str | None] = mapped_column(Text, nullable=True)
    immobilization_status: Mapped[str | None] = mapped_column(Text, nullable=True)
    permitted_rom_min_deg: Mapped[float | None] = mapped_column(Float, nullable=True)
    permitted_rom_max_deg: Mapped[float | None] = mapped_column(Float, nullable=True)
    restrictions: Mapped[str | None] = mapped_column(Text, nullable=True)
    stop_instructions: Mapped[str | None] = mapped_column(Text, nullable=True)
    prescribed_exercises_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    clarification_needed_reasons_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="[]"
    )
    catalog_mapping_version: Mapped[str] = mapped_column(
        String(64), nullable=False, default="wrist_catalog_map_v1"
    )

    reviewed_by_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_by_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_demo_sample: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    revisions: Mapped[list["PrescriptionRevision"]] = relationship(
        back_populates="prescription",
        cascade="all, delete-orphan",
        order_by="PrescriptionRevision.revision_number.asc()",
    )


class PrescriptionRevision(Base):
    __tablename__ = "prescription_revisions"
    __table_args__ = (
        UniqueConstraint("prescription_id", "revision_number", name="uq_prescription_revision_num"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    prescription_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("rehabilitation_prescriptions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    revision_number: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    changed_by_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    changed_by_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    changed_by_role: Mapped[str | None] = mapped_column(String(32), nullable=True)
    source_verification_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="patient_reported"
    )
    reviewed_snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    changed_fields_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    prescription: Mapped[RehabilitationPrescription] = relationship(back_populates="revisions")


class PlanExercise(Base):
    __tablename__ = "plan_exercises"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    plan_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("exercise_plans.id", ondelete="CASCADE"), index=True, nullable=False
    )
    exercise_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("exercises.id", ondelete="RESTRICT"), nullable=False
    )
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sets: Mapped[int] = mapped_column(Integer, nullable=False)
    reps_per_set: Mapped[int] = mapped_column(Integer, nullable=False)
    hold_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    frequency_per_day: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    target_rom_deg: Mapped[float | None] = mapped_column(Float, nullable=True)
    clinician_notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    plan: Mapped[ExercisePlan] = relationship(back_populates="items")
    exercise: Mapped[Exercise] = relationship()
