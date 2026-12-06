"""add demo expiration and append-only prescription revisions

Revision ID: f4b8c2a19d01
Revises: c2e1f9a4b7d3
Create Date: 2026-12-07 02:10:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f4b8c2a19d01"
down_revision: str | None = "c2e1f9a4b7d3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("demo_expires_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "prescription_revisions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("prescription_id", sa.String(length=36), nullable=False),
        sa.Column("revision_number", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=32), nullable=False),
        sa.Column("changed_by_user_id", sa.String(length=36), nullable=True),
        sa.Column("changed_by_name", sa.String(length=150), nullable=True),
        sa.Column("changed_by_role", sa.String(length=32), nullable=True),
        sa.Column("source_verification_status", sa.String(length=32), nullable=False),
        sa.Column("reviewed_snapshot_json", sa.Text(), nullable=False),
        sa.Column("changed_fields_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["changed_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["prescription_id"], ["rehabilitation_prescriptions.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "prescription_id", "revision_number", name="uq_prescription_revision_num"
        ),
    )
    op.create_index(
        "ix_prescription_revisions_prescription_id",
        "prescription_revisions",
        ["prescription_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_prescription_revisions_prescription_id",
        table_name="prescription_revisions",
    )
    op.drop_table("prescription_revisions")
    op.drop_column("users", "demo_expires_at")
