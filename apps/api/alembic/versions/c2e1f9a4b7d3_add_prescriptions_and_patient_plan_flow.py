"""add rehabilitation prescriptions and patient-first plan provenance

Revision ID: c2e1f9a4b7d3
Revises: a41c92b7e110
Create Date: 2026-12-07 01:35:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "c2e1f9a4b7d3"
down_revision: str | None = "a41c92b7e110"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("is_demo_account", sa.Boolean(), nullable=False, server_default=sa.text("0")),
    )

    op.create_table(
        "rehabilitation_prescriptions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("case_id", sa.String(length=36), nullable=False),
        sa.Column("uploaded_by_id", sa.String(length=36), nullable=True),
        sa.Column("source_kind", sa.String(length=32), nullable=False),
        sa.Column("source_verification_status", sa.String(length=32), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=True),
        sa.Column("document_rel_path", sa.String(length=255), nullable=True),
        sa.Column("mime_type", sa.String(length=64), nullable=True),
        sa.Column("file_size_bytes", sa.Integer(), nullable=True),
        sa.Column("sha256_hex", sa.String(length=64), nullable=True),
        sa.Column("extraction_status", sa.String(length=32), nullable=False),
        sa.Column("document_classification", sa.String(length=64), nullable=False),
        sa.Column("raw_extracted_text", sa.Text(), nullable=True),
        sa.Column("original_extracted_json", sa.Text(), nullable=True),
        sa.Column("source_references_json", sa.Text(), nullable=True),
        sa.Column("extraction_notes", sa.Text(), nullable=True),
        sa.Column("prescribing_professional", sa.String(length=150), nullable=True),
        sa.Column("prescription_date", sa.Date(), nullable=True),
        sa.Column("prescribed_side", sa.String(length=16), nullable=True),
        sa.Column("clearance_status", sa.String(length=32), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("review_date", sa.Date(), nullable=True),
        sa.Column("start_condition", sa.Text(), nullable=True),
        sa.Column("immobilization_status", sa.Text(), nullable=True),
        sa.Column("permitted_rom_min_deg", sa.Float(), nullable=True),
        sa.Column("permitted_rom_max_deg", sa.Float(), nullable=True),
        sa.Column("restrictions", sa.Text(), nullable=True),
        sa.Column("stop_instructions", sa.Text(), nullable=True),
        sa.Column("prescribed_exercises_json", sa.Text(), nullable=False),
        sa.Column("clarification_needed_reasons_json", sa.Text(), nullable=False),
        sa.Column("catalog_mapping_version", sa.String(length=64), nullable=False),
        sa.Column("reviewed_by_user_id", sa.String(length=36), nullable=True),
        sa.Column("reviewed_by_name", sa.String(length=150), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_demo_sample", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["case_id"], ["wrist_cases.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["reviewed_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["uploaded_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_rehabilitation_prescriptions_case_id",
        "rehabilitation_prescriptions",
        ["case_id"],
        unique=False,
    )

    with op.batch_alter_table("exercise_plans") as batch_op:
        batch_op.add_column(
            sa.Column(
                "plan_source",
                sa.String(length=32),
                nullable=False,
                server_default="clinician_approved",
            )
        )
        batch_op.add_column(sa.Column("prescription_id", sa.String(length=36), nullable=True))
        batch_op.add_column(
            sa.Column(
                "source_verification_status",
                sa.String(length=32),
                nullable=False,
                server_default="clinician_verified",
            )
        )
        batch_op.add_column(sa.Column("prescription_date", sa.Date(), nullable=True))
        batch_op.add_column(sa.Column("reviewed_by_user_id", sa.String(length=36), nullable=True))
        batch_op.add_column(sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(
            sa.Column("catalog_mapping_version", sa.String(length=64), nullable=True)
        )
        batch_op.add_column(sa.Column("clarification_reasons_json", sa.Text(), nullable=True))
        batch_op.create_foreign_key(
            "fk_exercise_plans_prescription_id",
            "rehabilitation_prescriptions",
            ["prescription_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_foreign_key(
            "fk_exercise_plans_reviewed_by_user_id",
            "users",
            ["reviewed_by_user_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_index(
            "ix_exercise_plans_prescription_id", ["prescription_id"], unique=False
        )

    # Preserve clinician_verified on existing approved/active/superseded plans while accurately
    # labeling unapproved legacy draft templates as unverified.
    op.execute(
        sa.text(
            "UPDATE exercise_plans "
            "SET plan_source = 'draft_template', source_verification_status = 'unverified' "
            "WHERE status = 'draft' AND approved_by_id IS NULL"
        )
    )

    op.add_column(
        "exercise_sessions",
        sa.Column("is_demo_session", sa.Boolean(), nullable=False, server_default=sa.text("0")),
    )


def downgrade() -> None:
    op.drop_column("exercise_sessions", "is_demo_session")

    with op.batch_alter_table("exercise_plans") as batch_op:
        batch_op.drop_index("ix_exercise_plans_prescription_id")
        batch_op.drop_constraint("fk_exercise_plans_reviewed_by_user_id", type_="foreignkey")
        batch_op.drop_constraint("fk_exercise_plans_prescription_id", type_="foreignkey")
        batch_op.drop_column("clarification_reasons_json")
        batch_op.drop_column("catalog_mapping_version")
        batch_op.drop_column("reviewed_at")
        batch_op.drop_column("reviewed_by_user_id")
        batch_op.drop_column("prescription_date")
        batch_op.drop_column("source_verification_status")
        batch_op.drop_column("prescription_id")
        batch_op.drop_column("plan_source")

    op.drop_index(
        "ix_rehabilitation_prescriptions_case_id", table_name="rehabilitation_prescriptions"
    )
    op.drop_table("rehabilitation_prescriptions")
    op.drop_column("users", "is_demo_account")
