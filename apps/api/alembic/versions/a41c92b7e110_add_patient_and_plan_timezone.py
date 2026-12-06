"""add patient and plan timezone

Revision ID: a41c92b7e110
Revises: 8f9482a83d38
Create Date: 2026-12-06 13:02:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a41c92b7e110"
down_revision: str | None = "8f9482a83d38"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("timezone", sa.String(length=64), nullable=False, server_default="UTC"),
    )
    op.add_column(
        "exercise_plans",
        sa.Column("schedule_timezone", sa.String(length=64), nullable=False, server_default="UTC"),
    )


def downgrade() -> None:
    op.drop_column("exercise_plans", "schedule_timezone")
    op.drop_column("users", "timezone")
