"""runs and training week

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-26 21:30:00

The runs, their limits in bpm, and which session goes on which day (requirements §8.10).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KINDS = "'easy', 'long', 'intervals'"


def _created_at() -> sa.Column[sa.DateTime]:
    now = sa.text("(CURRENT_TIMESTAMP)")
    return sa.Column("created_at", sa.DateTime(timezone=True), server_default=now, nullable=False)


def upgrade() -> None:
    op.create_table(
        "heart_rate",
        sa.Column("id", sa.Integer(), nullable=False),
        _created_at(),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("max_hr", sa.Integer(), nullable=False),
        sa.Column("zone_2_top", sa.Integer(), nullable=False),
        sa.Column("highest_seen", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "zone_2_top < max_hr AND max_hr <= 230", name=op.f("ck_heart_rate_limits")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_heart_rate")),
        sa.UniqueConstraint("effective_from", name=op.f("uq_heart_rate_effective_from")),
    )
    op.create_table(
        "week_pattern",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("weekday", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("session", sa.Text(), nullable=False),
        sa.CheckConstraint("weekday >= 0 AND weekday <= 6", name=op.f("ck_week_pattern_weekday")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_week_pattern")),
        sa.UniqueConstraint("weekday", "position", name=op.f("uq_week_pattern_weekday")),
    )
    op.create_table(
        "week_day",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("sessions", sa.JSON(), nullable=False),
        sa.Column("saved_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("day", name=op.f("pk_week_day")),
    )
    op.create_table(
        "planned_run",
        sa.Column("id", sa.Integer(), nullable=False),
        _created_at(),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("plan", sa.JSON(), nullable=False),
        sa.Column("garmin_workout_id", sa.BigInteger(), nullable=True),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(f"kind IN ({KINDS})", name=op.f("ck_planned_run_kind")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_planned_run")),
    )
    op.create_index(op.f("ix_planned_run_day"), "planned_run", ["day"])
    op.create_table(
        "run_log",
        sa.Column("id", sa.Integer(), nullable=False),
        _created_at(),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("started_at", sa.Text(), nullable=False),
        sa.Column("garmin_activity_id", sa.BigInteger(), nullable=False),
        sa.Column("planned_run_id", sa.Integer(), nullable=True),
        sa.Column("kind", sa.Text(), nullable=True),
        sa.Column("distance_m", sa.Float(), nullable=False),
        sa.Column("duration_s", sa.Float(), nullable=False),
        sa.Column("main_s", sa.Float(), nullable=False),
        sa.Column("avg_hr", sa.Integer(), nullable=True),
        sa.Column("max_hr", sa.Integer(), nullable=True),
        sa.Column("under_share", sa.Float(), nullable=True),
        sa.Column("repeats", sa.Integer(), nullable=False),
        sa.Column("as_planned", sa.Boolean(), nullable=True),
        sa.Column("one_off", sa.Boolean(), nullable=False),
        sa.Column("chart", sa.JSON(), nullable=False),
        sa.CheckConstraint(f"kind IS NULL OR kind IN ({KINDS})", name=op.f("ck_run_log_kind")),
        sa.ForeignKeyConstraint(
            ["planned_run_id"],
            ["planned_run.id"],
            name=op.f("fk_run_log_planned_run_id_planned_run"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_run_log")),
        sa.UniqueConstraint("garmin_activity_id", name=op.f("uq_run_log_garmin_activity_id")),
        sa.UniqueConstraint("planned_run_id", name=op.f("uq_run_log_planned_run_id")),
    )
    op.create_index(op.f("ix_run_log_day"), "run_log", ["day"])


def downgrade() -> None:
    op.drop_index(op.f("ix_run_log_day"), table_name="run_log")
    op.drop_table("run_log")
    op.drop_index(op.f("ix_planned_run_day"), table_name="planned_run")
    op.drop_table("planned_run")
    op.drop_table("week_day")
    op.drop_table("week_pattern")
    op.drop_table("heart_rate")
