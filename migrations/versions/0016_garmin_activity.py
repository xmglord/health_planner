"""garmin activity

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-27 18:00:00

What the watch says of each activity as a whole (R9.60), for the days that passed. The sets and
the runs keep their own tables: the rules read those, and only a person reads these.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "garmin_activity",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column("garmin_activity_id", sa.BigInteger(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("started_at", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("duration_s", sa.Float(), nullable=False),
        sa.Column("distance_m", sa.Float(), nullable=False),
        sa.Column("kcal", sa.Integer(), nullable=True),
        sa.Column("avg_hr", sa.Integer(), nullable=True),
        sa.Column("max_hr", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "kind IN ('strength', 'run', 'walk', 'other')", name=op.f("ck_garmin_activity_kind")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_garmin_activity")),
        sa.UniqueConstraint(
            "garmin_activity_id", name=op.f("uq_garmin_activity_garmin_activity_id")
        ),
    )
    op.create_index(op.f("ix_garmin_activity_day"), "garmin_activity", ["day"])
    op.create_table(
        "garmin_week",
        sa.Column("monday", sa.Date(), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("monday", name=op.f("pk_garmin_week")),
    )


def downgrade() -> None:
    op.drop_table("garmin_week")
    op.drop_index(op.f("ix_garmin_activity_day"), table_name="garmin_activity")
    op.drop_table("garmin_activity")
