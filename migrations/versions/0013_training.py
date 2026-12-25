"""training

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-25 14:13:00

The program, the planned sessions, the sets done and what the watch returned (architecture §7.4).
Only new tables.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "garmin_snapshot",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column("garmin_activity_id", sa.BigInteger(), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("workout_ids", sa.JSON(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_garmin_snapshot")),
    )
    with op.batch_alter_table("garmin_snapshot", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_garmin_snapshot_garmin_activity_id"),
            ["garmin_activity_id"],
            unique=False,
        )

    op.create_table(
        "implement",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("unit", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "kind IN ('fixed_set', 'configurable', 'ordinal', 'equipment')",
            name=op.f("ck_implement_kind"),
        ),
        sa.CheckConstraint(
            "kind NOT IN ('fixed_set', 'configurable') OR unit IN ('kg', 'lb')",
            name=op.f("ck_implement_unit"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_implement")),
        sa.UniqueConstraint("name", name=op.f("uq_implement_name")),
    )
    op.create_table(
        "ladder",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ladder")),
        sa.UniqueConstraint("name", name=op.f("uq_ladder_name")),
    )
    op.create_table(
        "session_type",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("weekdays", sa.JSON(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_session_type")),
        sa.UniqueConstraint("name", name=op.f("uq_session_type_name")),
    )
    op.create_table(
        "training_proposal",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column("proposed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("request", sa.JSON(), nullable=False),
        sa.Column("lines", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_training_proposal")),
    )
    op.create_table(
        "exercise",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("ladder_id", sa.Integer(), nullable=True),
        sa.Column("rung", sa.Integer(), nullable=True),
        sa.Column("measure", sa.Text(), nullable=False),
        sa.Column("laterality", sa.Text(), nullable=False),
        sa.Column("bodyweight", sa.Boolean(), nullable=False),
        sa.Column("big_jump", sa.Boolean(), nullable=False),
        sa.Column("regions", sa.JSON(), nullable=False),
        sa.Column("garmin_category", sa.Text(), nullable=True),
        sa.Column("garmin_name", sa.Text(), nullable=True),
        sa.Column("garmin_weighted_name", sa.Text(), nullable=True),
        sa.Column("garmin_aliases", sa.JSON(), nullable=False),
        sa.Column("setup_note", sa.Text(), nullable=True),
        sa.Column("setup_offset_s", sa.Integer(), nullable=False),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "laterality IN ('bilateral', 'unilateral', 'alternating')",
            name=op.f("ck_exercise_laterality"),
        ),
        sa.CheckConstraint("measure IN ('reps', 'seconds')", name=op.f("ck_exercise_measure")),
        sa.CheckConstraint("(ladder_id IS NULL) = (rung IS NULL)", name=op.f("ck_exercise_rung")),
        sa.ForeignKeyConstraint(
            ["ladder_id"], ["ladder.id"], name=op.f("fk_exercise_ladder_id_ladder")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_exercise")),
        sa.UniqueConstraint("name", name=op.f("uq_exercise_name")),
    )
    op.create_table(
        "implement_load",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column("implement_id", sa.Integer(), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("load", sa.Float(), nullable=True),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("base", sa.Boolean(), nullable=False),
        sa.Column("measured", sa.Boolean(), nullable=False),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("load IS NULL OR load > 0", name=op.f("ck_implement_load_load")),
        sa.ForeignKeyConstraint(
            ["implement_id"],
            ["implement.id"],
            name=op.f("fk_implement_load_implement_id_implement"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_implement_load")),
        sa.UniqueConstraint(
            "implement_id", "label", name=op.f("uq_implement_load_implement_id_label")
        ),
    )
    op.create_table(
        "planned_session",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("session_type_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("request", sa.JSON(), nullable=False),
        sa.Column("garmin_workout_id", sa.BigInteger(), nullable=True),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('saved', 'done')", name=op.f("ck_planned_session_status")),
        sa.ForeignKeyConstraint(
            ["session_type_id"],
            ["session_type.id"],
            name=op.f("fk_planned_session_session_type_id_session_type"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_planned_session")),
    )
    with op.batch_alter_table("planned_session", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_planned_session_day"), ["day"], unique=False)

    op.create_table(
        "exercise_equipment",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("exercise_id", sa.Integer(), nullable=False),
        sa.Column("implement_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["exercise_id"],
            ["exercise.id"],
            name=op.f("fk_exercise_equipment_exercise_id_exercise"),
        ),
        sa.ForeignKeyConstraint(
            ["implement_id"],
            ["implement.id"],
            name=op.f("fk_exercise_equipment_implement_id_implement"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_exercise_equipment")),
    )
    with op.batch_alter_table("exercise_equipment", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_exercise_equipment_exercise_id"), ["exercise_id"], unique=False
        )

    op.create_table(
        "exercise_slot",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("exercise_id", sa.Integer(), nullable=False),
        sa.Column("implement_id", sa.Integer(), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.CheckConstraint("count > 0", name=op.f("ck_exercise_slot_count")),
        sa.ForeignKeyConstraint(
            ["exercise_id"], ["exercise.id"], name=op.f("fk_exercise_slot_exercise_id_exercise")
        ),
        sa.ForeignKeyConstraint(
            ["implement_id"], ["implement.id"], name=op.f("fk_exercise_slot_implement_id_implement")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_exercise_slot")),
    )
    with op.batch_alter_table("exercise_slot", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_exercise_slot_exercise_id"), ["exercise_id"], unique=False
        )

    op.create_table(
        "progression_params",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column("exercise_id", sa.Integer(), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("r_min", sa.Integer(), nullable=False),
        sa.Column("r_max", sa.Integer(), nullable=False),
        sa.Column("p", sa.Float(), nullable=False),
        sa.Column("sessions_to_advance", sa.Integer(), nullable=False),
        sa.Column("revert_margin", sa.Integer(), nullable=False),
        sa.Column("jump_margin", sa.Integer(), nullable=False),
        sa.Column("stall_exposures", sa.Integer(), nullable=False),
        sa.Column("working_sets", sa.Integer(), nullable=False),
        sa.Column("max_sets", sa.Integer(), nullable=False),
        sa.CheckConstraint("p >= 0.02 AND p <= 0.10", name=op.f("ck_progression_params_p")),
        sa.CheckConstraint(
            "r_min > 0 AND r_max >= r_min", name=op.f("ck_progression_params_range")
        ),
        sa.ForeignKeyConstraint(
            ["exercise_id"],
            ["exercise.id"],
            name=op.f("fk_progression_params_exercise_id_exercise"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_progression_params")),
    )
    with op.batch_alter_table("progression_params", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_progression_params_exercise_id"), ["exercise_id"], unique=False
        )

    op.create_table(
        "track",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("rule", sa.Text(), nullable=False),
        sa.Column("exercise_id", sa.Integer(), nullable=False),
        sa.Column("start_load", sa.JSON(), nullable=False),
        sa.CheckConstraint(
            "rule IN ('double_progression', 'ladder', 'none')", name=op.f("ck_track_rule")
        ),
        sa.ForeignKeyConstraint(
            ["exercise_id"], ["exercise.id"], name=op.f("fk_track_exercise_id_exercise")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_track")),
        sa.UniqueConstraint("name", name=op.f("uq_track_name")),
    )
    op.create_table(
        "training_session",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("planned_session_id", sa.Integer(), nullable=True),
        sa.Column("garmin_activity_id", sa.BigInteger(), nullable=True),
        sa.Column("logged_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "(source = 'garmin') = (garmin_activity_id IS NOT NULL)",
            name=op.f("ck_training_session_activity"),
        ),
        sa.CheckConstraint("kind IN ('strength')", name=op.f("ck_training_session_kind")),
        sa.CheckConstraint(
            "source IN ('manual', 'garmin')", name=op.f("ck_training_session_source")
        ),
        sa.ForeignKeyConstraint(
            ["planned_session_id"],
            ["planned_session.id"],
            name=op.f("fk_training_session_planned_session_id_planned_session"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_training_session")),
        sa.UniqueConstraint(
            "garmin_activity_id", name=op.f("uq_training_session_garmin_activity_id")
        ),
        sa.UniqueConstraint(
            "planned_session_id", name=op.f("uq_training_session_planned_session_id")
        ),
    )
    with op.batch_alter_table("training_session", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_training_session_day"), ["day"], unique=False)

    op.create_table(
        "prescription",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column("planned_session_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("track_id", sa.Integer(), nullable=False),
        sa.Column("exercise_id", sa.Integer(), nullable=False),
        sa.Column("params_id", sa.Integer(), nullable=False),
        sa.Column("set_type", sa.Text(), nullable=False),
        sa.Column("segment", sa.Integer(), nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("rule_outcome", sa.Text(), nullable=False),
        sa.Column("rule_inputs", sa.JSON(), nullable=False),
        sa.Column("override_reason", sa.Text(), nullable=True),
        sa.Column("station", sa.Text(), nullable=True),
        sa.Column("transition_note", sa.Text(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "kind <> 'override' OR override_reason IS NOT NULL",
            name=op.f("ck_prescription_override"),
        ),
        sa.CheckConstraint(
            "kind IN ('regular', 'hold', 'override', 'deload')", name=op.f("ck_prescription_kind")
        ),
        sa.CheckConstraint(
            "set_type IN ('working', 'drop', 'max_test', 'warmup', 'skill')",
            name=op.f("ck_prescription_set_type"),
        ),
        sa.ForeignKeyConstraint(
            ["exercise_id"], ["exercise.id"], name=op.f("fk_prescription_exercise_id_exercise")
        ),
        sa.ForeignKeyConstraint(
            ["params_id"],
            ["progression_params.id"],
            name=op.f("fk_prescription_params_id_progression_params"),
        ),
        sa.ForeignKeyConstraint(
            ["planned_session_id"],
            ["planned_session.id"],
            name=op.f("fk_prescription_planned_session_id_planned_session"),
        ),
        sa.ForeignKeyConstraint(
            ["track_id"], ["track.id"], name=op.f("fk_prescription_track_id_track")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_prescription")),
    )
    with op.batch_alter_table("prescription", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_prescription_planned_session_id"), ["planned_session_id"], unique=False
        )

    op.create_table(
        "progression_hold",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column("track_id", sa.Integer(), nullable=False),
        sa.Column("from_day", sa.Date(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("released_on", sa.Date(), nullable=True),
        sa.ForeignKeyConstraint(
            ["track_id"], ["track.id"], name=op.f("fk_progression_hold_track_id_track")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_progression_hold")),
    )
    with op.batch_alter_table("progression_hold", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_progression_hold_track_id"), ["track_id"], unique=False
        )

    op.create_table(
        "session_template_item",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column("session_type_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("track_id", sa.Integer(), nullable=False),
        sa.Column("set_type", sa.Text(), nullable=False),
        sa.Column("segment", sa.Integer(), nullable=True),
        sa.Column("station", sa.Text(), nullable=True),
        sa.Column("transition_note", sa.Text(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(set_type = 'drop') = (segment IS NOT NULL)",
            name=op.f("ck_session_template_item_segment"),
        ),
        sa.CheckConstraint(
            "set_type IN ('working', 'drop', 'max_test', 'warmup', 'skill')",
            name=op.f("ck_session_template_item_set_type"),
        ),
        sa.ForeignKeyConstraint(
            ["session_type_id"],
            ["session_type.id"],
            name=op.f("fk_session_template_item_session_type_id_session_type"),
        ),
        sa.ForeignKeyConstraint(
            ["track_id"], ["track.id"], name=op.f("fk_session_template_item_track_id_track")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_session_template_item")),
    )
    with op.batch_alter_table("session_template_item", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_session_template_item_session_type_id"),
            ["session_type_id"],
            unique=False,
        )

    op.create_table(
        "prescribed_set",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("prescription_id", sa.Integer(), nullable=False),
        sa.Column("round", sa.Integer(), nullable=False),
        sa.Column("side", sa.Text(), nullable=True),
        sa.Column("target", sa.Float(), nullable=False),
        sa.Column("load", sa.JSON(), nullable=False),
        sa.CheckConstraint(
            "side IS NULL OR side IN ('left', 'right')", name=op.f("ck_prescribed_set_side")
        ),
        sa.CheckConstraint("target > 0", name=op.f("ck_prescribed_set_target")),
        sa.ForeignKeyConstraint(
            ["prescription_id"],
            ["prescription.id"],
            name=op.f("fk_prescribed_set_prescription_id_prescription"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_prescribed_set")),
    )
    with op.batch_alter_table("prescribed_set", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_prescribed_set_prescription_id"), ["prescription_id"], unique=False
        )

    op.create_table(
        "logged_set",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column("training_session_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("track_id", sa.Integer(), nullable=False),
        sa.Column("exercise_id", sa.Integer(), nullable=False),
        sa.Column("prescribed_set_id", sa.Integer(), nullable=True),
        sa.Column("set_type", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("round", sa.Integer(), nullable=False),
        sa.Column("side", sa.Text(), nullable=True),
        sa.Column("reps", sa.Float(), nullable=True),
        sa.Column("seconds", sa.Float(), nullable=True),
        sa.Column("load", sa.JSON(), nullable=False),
        sa.Column("rir", sa.Float(), nullable=True),
        sa.Column("origin", sa.Text(), nullable=False),
        sa.Column("garmin_set_index", sa.Integer(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("superseded_by", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "kind IN ('regular', 'hold', 'override', 'deload')", name=op.f("ck_logged_set_kind")
        ),
        sa.CheckConstraint(
            "origin IN ('manual', 'watch_planned', 'watch_confirmed')",
            name=op.f("ck_logged_set_origin"),
        ),
        sa.CheckConstraint(
            "set_type IN ('working', 'drop', 'max_test', 'warmup', 'skill')",
            name=op.f("ck_logged_set_set_type"),
        ),
        sa.CheckConstraint(
            "side IS NULL OR side IN ('left', 'right')", name=op.f("ck_logged_set_side")
        ),
        sa.CheckConstraint(
            "(reps IS NULL) <> (seconds IS NULL)", name=op.f("ck_logged_set_measure")
        ),
        sa.CheckConstraint(
            "rir IS NULL OR (rir >= 0 AND rir <= 10)", name=op.f("ck_logged_set_rir")
        ),
        sa.ForeignKeyConstraint(
            ["exercise_id"], ["exercise.id"], name=op.f("fk_logged_set_exercise_id_exercise")
        ),
        sa.ForeignKeyConstraint(
            ["prescribed_set_id"],
            ["prescribed_set.id"],
            name=op.f("fk_logged_set_prescribed_set_id_prescribed_set"),
        ),
        sa.ForeignKeyConstraint(
            ["superseded_by"],
            ["logged_set.id"],
            name=op.f("fk_logged_set_superseded_by_logged_set"),
        ),
        sa.ForeignKeyConstraint(
            ["track_id"], ["track.id"], name=op.f("fk_logged_set_track_id_track")
        ),
        sa.ForeignKeyConstraint(
            ["training_session_id"],
            ["training_session.id"],
            name=op.f("fk_logged_set_training_session_id_training_session"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_logged_set")),
    )
    with op.batch_alter_table("logged_set", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_logged_set_track_id"), ["track_id"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_logged_set_training_session_id"), ["training_session_id"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("logged_set", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_logged_set_training_session_id"))
        batch_op.drop_index(batch_op.f("ix_logged_set_track_id"))

    op.drop_table("logged_set")
    with op.batch_alter_table("prescribed_set", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_prescribed_set_prescription_id"))

    op.drop_table("prescribed_set")
    with op.batch_alter_table("session_template_item", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_session_template_item_session_type_id"))

    op.drop_table("session_template_item")
    with op.batch_alter_table("progression_hold", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_progression_hold_track_id"))

    op.drop_table("progression_hold")
    with op.batch_alter_table("prescription", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_prescription_planned_session_id"))

    op.drop_table("prescription")
    with op.batch_alter_table("training_session", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_training_session_day"))

    op.drop_table("training_session")
    op.drop_table("track")
    with op.batch_alter_table("progression_params", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_progression_params_exercise_id"))

    op.drop_table("progression_params")
    with op.batch_alter_table("exercise_slot", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_exercise_slot_exercise_id"))

    op.drop_table("exercise_slot")
    with op.batch_alter_table("exercise_equipment", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_exercise_equipment_exercise_id"))

    op.drop_table("exercise_equipment")
    with op.batch_alter_table("planned_session", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_planned_session_day"))

    op.drop_table("planned_session")
    op.drop_table("implement_load")
    op.drop_table("exercise")
    op.drop_table("training_proposal")
    op.drop_table("session_type")
    op.drop_table("ladder")
    op.drop_table("implement")
    with op.batch_alter_table("garmin_snapshot", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_garmin_snapshot_garmin_activity_id"))

    op.drop_table("garmin_snapshot")
