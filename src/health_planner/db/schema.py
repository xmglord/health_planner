"""Tables of increments 1 and 2 (architecture sections 3 and 7.4, as amended).

Written in portable SQLAlchemy Core (ADR 0003). Rows are never edited in place: a correction
writes a new row and points the old one at it through `superseded_by` (I8). Totals and stock are
never stored (I1, I7).
"""

from datetime import datetime

import sqlalchemy as sa

metadata = sa.MetaData(
    naming_convention={
        "ix": "ix_%(table_name)s_%(column_0_N_name)s",
        "uq": "uq_%(table_name)s_%(column_0_N_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    }
)

NUTRIENT_COLUMNS = (
    "kcal",
    "protein_g",
    "fat_g",
    "carbs_g",
    "saturated_fat_g",
    "trans_fat_g",
    "sugars_g",
    "added_sugars_g",
    "fiber_g",
    "sodium_mg",
)


def _id() -> sa.Column[int]:
    return sa.Column("id", sa.Integer, primary_key=True)


def _created_at() -> sa.Column[datetime]:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )


def _superseded_by(table: str) -> sa.Column[int]:
    return sa.Column("superseded_by", sa.Integer, sa.ForeignKey(f"{table}.id"), nullable=True)


product = sa.Table(
    "product",
    metadata,
    _id(),
    _created_at(),
    sa.Column("name", sa.Text, nullable=False),
    sa.Column("brand", sa.Text),
    sa.Column("category", sa.Text, nullable=False),
    sa.Column("unit", sa.Text, nullable=False),
    sa.Column("basis_quantity", sa.Float, nullable=False),
    sa.Column("basis_unit", sa.Text, nullable=False),
    sa.Column("basis_state", sa.Text, nullable=False),
    *(sa.Column(n, sa.Float) for n in NUTRIENT_COLUMNS),
    sa.Column("source", sa.Text, nullable=False),
    sa.Column("source_detail", sa.Text),
    sa.Column("package_quantity", sa.Float),
    sa.Column("yield_ratio", sa.Float),
    sa.Column("density_g_per_ml", sa.Float),
    sa.Column("piece_weight_g", sa.Float),
    # The label's own basis when it was not 100 g or 100 ml; the row is stored per 100 (0006).
    sa.Column("printed_basis_quantity", sa.Float),
    sa.Column("printed_basis_unit", sa.Text),
    sa.Column("status", sa.Text, nullable=False),
    _superseded_by("product"),
    sa.Column("supersede_reason", sa.Text),
    sa.Column("retired_at", sa.DateTime(timezone=True)),  # out of the catalog (0014)
    # A proposed correction: the confirmed product it corrects and why, until confirmed (0003).
    sa.Column("corrects_id", sa.Integer, sa.ForeignKey("product.id")),
    sa.Column("correction_reason", sa.Text),
    sa.CheckConstraint(
        "category IN ('staple', 'occasional', 'one_off', 'candidate')", name="category"
    ),
    sa.CheckConstraint("unit IN ('g', 'ml', 'piece')", name="unit"),
    sa.CheckConstraint("basis_unit IN ('g', 'ml', 'piece')", name="basis_unit"),
    sa.CheckConstraint("basis_state IN ('as_sold', 'thawed', 'prepared')", name="basis_state"),
    sa.CheckConstraint(
        "source IN ('label', 'generic', 'third_party_db', 'estimated')", name="source"
    ),
    sa.CheckConstraint("status IN ('proposed', 'confirmed')", name="status"),
    sa.CheckConstraint(
        "supersede_reason IS NULL OR supersede_reason IN "
        "('transcription_error', 'label_changed', 'missing_value', 'recategorized')",
        name="supersede_reason",
    ),
    sa.CheckConstraint(
        "correction_reason IS NULL OR correction_reason IN "
        "('transcription_error', 'label_changed', 'missing_value', 'recategorized')",
        name="correction_reason",
    ),
    sa.CheckConstraint("(corrects_id IS NULL) = (correction_reason IS NULL)", name="correction"),
    # A product logged in pieces needs a piece weight, or coverage cannot count it (R4.9).
    sa.CheckConstraint("unit <> 'piece' OR piece_weight_g IS NOT NULL", name="piece_weight"),
    sa.CheckConstraint("basis_quantity > 0", name="basis_quantity"),
)

day = sa.Table(
    "day",
    metadata,
    _id(),
    _created_at(),
    sa.Column("date", sa.Date, nullable=False, unique=True),
    sa.Column("planned_type", sa.Text),
    sa.Column("actual_type", sa.Text),
    sa.Column("flag_travel", sa.Boolean, nullable=False, server_default=sa.false()),
    sa.Column("flag_atypical", sa.Boolean, nullable=False, server_default=sa.false()),
    sa.Column("closed_at", sa.DateTime(timezone=True)),
    sa.Column("note", sa.Text),
)

plan_template_item = sa.Table(
    "plan_template_item",
    metadata,
    _id(),
    _created_at(),
    sa.Column("day_type", sa.Text, nullable=False),
    sa.Column("meal", sa.Text, nullable=False),
    sa.Column("planned_time", sa.Time),
    sa.Column("product_id", sa.Integer, sa.ForeignKey("product.id")),
    sa.Column("quantity", sa.Float),
    sa.Column("unit", sa.Text),
    sa.Column("placeholder_text", sa.Text),
    sa.Column("note", sa.Text),
    _superseded_by("plan_template_item"),
    sa.Column("removed_at", sa.DateTime(timezone=True)),  # replaced with no successor (0004)
    sa.CheckConstraint("superseded_by IS NULL OR removed_at IS NULL", name="superseded_or_removed"),
    sa.CheckConstraint(
        "(product_id IS NULL) <> (placeholder_text IS NULL)", name="product_or_placeholder"
    ),
)

plan_item = sa.Table(
    "plan_item",
    metadata,
    _id(),
    _created_at(),
    sa.Column("day", sa.Date, nullable=False, index=True),
    sa.Column("meal", sa.Text, nullable=False),
    sa.Column("planned_time", sa.Time),
    sa.Column("product_id", sa.Integer, sa.ForeignKey("product.id")),
    sa.Column("quantity", sa.Float),
    sa.Column("unit", sa.Text),
    sa.Column("placeholder_text", sa.Text),
    sa.Column("note", sa.Text),
    # Weighed and waiting to be eaten, in the line's unit (0009); the plan itself does not change.
    sa.Column("prepared_quantity", sa.Float),
    sa.Column("prepared_at", sa.DateTime(timezone=True)),
    # The grams of a line planned in pieces (0010); prepared_quantity is then its pieces.
    sa.Column("prepared_g", sa.Float),
    # Changed after eating more than planned (0009); `quantity` keeps what was first planned.
    sa.Column("adjusted_quantity", sa.Float),
    sa.Column("adjusted_at", sa.DateTime(timezone=True)),
    _superseded_by("plan_item"),
    sa.Column("removed_at", sa.DateTime(timezone=True)),  # replaced with no successor (0004)
    sa.CheckConstraint("superseded_by IS NULL OR removed_at IS NULL", name="superseded_or_removed"),
    sa.CheckConstraint("meal IN ('breakfast', 'lunch', 'dinner', 'snack')", name="meal"),
    sa.CheckConstraint(
        "(product_id IS NULL) <> (placeholder_text IS NULL)", name="product_or_placeholder"
    ),
    sa.CheckConstraint("prepared_quantity IS NULL OR prepared_quantity > 0", name="prepared"),
    sa.CheckConstraint("adjusted_quantity IS NULL OR adjusted_quantity > 0", name="adjusted"),
    sa.CheckConstraint("prepared_g IS NULL OR prepared_g > 0", name="prepared_g"),
)

intake_entry = sa.Table(
    "intake_entry",
    metadata,
    _id(),
    _created_at(),
    sa.Column("day", sa.Date, nullable=False, index=True),
    sa.Column("meal", sa.Text, nullable=False),
    sa.Column("logged_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("product_id", sa.Integer, sa.ForeignKey("product.id")),
    sa.Column("quantity", sa.Float, nullable=False),
    sa.Column("unit", sa.Text, nullable=False),
    sa.Column("quantity_state", sa.Text),
    # Whole pieces eaten when the quantity is their measured weight: stock follows these (0008).
    sa.Column("pieces", sa.Float),
    sa.Column("provenance", sa.Text, nullable=False),
    sa.Column("confidence", sa.Float),
    sa.Column("free_item_name", sa.Text),
    sa.Column("free_kcal", sa.Float),
    sa.Column("free_protein_g", sa.Float),
    sa.Column("free_fat_g", sa.Float),
    sa.Column("free_carbs_g", sa.Float),
    sa.Column("price", sa.Float),
    sa.Column("occasion", sa.Text),
    sa.Column("plan_item_id", sa.Integer, sa.ForeignKey("plan_item.id")),
    _superseded_by("intake_entry"),
    # correct_entry with `remove`: superseded by nothing, kept for audit (I8; migration 0003).
    sa.Column("removed_at", sa.DateTime(timezone=True)),
    sa.CheckConstraint("meal IN ('breakfast', 'lunch', 'dinner', 'snack')", name="meal"),
    sa.CheckConstraint("superseded_by IS NULL OR removed_at IS NULL", name="superseded_or_removed"),
    sa.CheckConstraint(
        "provenance IN ('weighed', 'label_portion', 'estimated_photo', 'estimated_description')",
        name="provenance",
    ),
    sa.CheckConstraint("(product_id IS NULL) <> (free_item_name IS NULL)", name="product_or_free"),
    sa.CheckConstraint(
        "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)", name="confidence"
    ),
    sa.CheckConstraint("quantity > 0", name="quantity"),
    sa.CheckConstraint("pieces IS NULL OR pieces > 0", name="pieces"),
)

inventory_movement = sa.Table(
    "inventory_movement",
    metadata,
    _id(),
    _created_at(),
    sa.Column("product_id", sa.Integer, sa.ForeignKey("product.id"), nullable=False, index=True),
    sa.Column("kind", sa.Text, nullable=False),
    sa.Column("quantity", sa.Float, nullable=False),  # signed, in the product's unit, as sold
    sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("intake_entry_id", sa.Integer, sa.ForeignKey("intake_entry.id")),
    sa.Column("note", sa.Text),
    sa.CheckConstraint(
        "kind IN ('opening_balance', 'purchase', 'consumption', 'adjustment', 'waste', "
        "'other_use')",
        name="kind",
    ),
)

legacy_daily_summary = sa.Table(
    "legacy_daily_summary",
    metadata,
    _id(),
    _created_at(),
    sa.Column("day", sa.Date, nullable=False, unique=True),
    sa.Column("kcal", sa.Float),
    sa.Column("protein_g", sa.Float),
    sa.Column("provenance", sa.Text, nullable=False, server_default="legacy_llm_total"),
)

body_measurement = sa.Table(
    "body_measurement",
    metadata,
    _id(),
    _created_at(),
    sa.Column("day", sa.Date, nullable=False, index=True),
    sa.Column("measured_at", sa.DateTime(timezone=True)),  # null for imported rows (R4.11)
    sa.Column("weight_kg", sa.Float, nullable=False),
    sa.Column("fat_pct", sa.Float),
    sa.Column("muscle_pct", sa.Float),
    sa.Column("visceral_fat", sa.Float),
    sa.Column("condition", sa.Text),
    sa.Column("counts_for_day", sa.Boolean, nullable=False, server_default=sa.false()),
    sa.Column("removed_at", sa.DateTime(timezone=True)),  # corrected or taken back (0011)
    sa.CheckConstraint("weight_kg >= 30 AND weight_kg <= 300", name="weight"),
    sa.CheckConstraint("fat_pct IS NULL OR (fat_pct >= 2 AND fat_pct <= 70)", name="fat_pct"),
)

target_set = sa.Table(
    "target_set",
    metadata,
    _id(),
    _created_at(),
    sa.Column("effective_from", sa.Date, nullable=False, index=True),
    sa.Column("method", sa.Text, nullable=False),
    sa.Column("weekly_pattern", sa.JSON),
    # estimator inputs (window, slope, mean intake, energy density), or a manual set's reason
    sa.Column("inputs", sa.JSON),
    sa.Column("accepted_at", sa.DateTime(timezone=True)),
    sa.CheckConstraint("method IN ('imported', 'estimated', 'respread', 'manual')", name="method"),
)

target_by_day_type = sa.Table(
    "target_by_day_type",
    metadata,
    _id(),
    sa.Column("target_set_id", sa.Integer, sa.ForeignKey("target_set.id"), nullable=False),
    sa.Column("day_type", sa.Text, nullable=False),
    sa.Column("kcal", sa.Float),
    sa.Column("protein_g", sa.Float),
    sa.Column("protein_g_max", sa.Float),
    sa.Column("fat_g_min", sa.Float),
    sa.UniqueConstraint("target_set_id", "day_type"),
)

idempotency_record = sa.Table(
    "idempotency_record",
    metadata,
    _id(),
    _created_at(),
    sa.Column("tool", sa.Text, nullable=False),
    sa.Column("key", sa.Text, nullable=False),
    sa.Column("payload_hash", sa.Text, nullable=False),
    sa.Column("result", sa.JSON, nullable=False),
    sa.UniqueConstraint("tool", "key"),
)

# What each call to a model cost, to stop at the month's limit (ADR 0010). Never what it read.
model_call = sa.Table(
    "model_call",
    metadata,
    _id(),
    _created_at(),
    sa.Column("called_at", sa.DateTime(timezone=True), nullable=False, index=True),
    sa.Column("purpose", sa.Text, nullable=False),
    sa.Column("model", sa.Text, nullable=False),
    sa.Column("input_tokens", sa.Integer, nullable=False),
    sa.Column("output_tokens", sa.Integer, nullable=False),
    sa.Column("cost_usd", sa.Float, nullable=False),
)

# Training (architecture §7.4) ---------------------------------------------------------------------
#
# The program (ladders to template items) is loaded from a file by an operator command
# (service/program.py) and changes rarely. A load is stored as the parts used, by name
# ({implement: [part]}), never as kilograms, which are computed (I1).

SET_TYPES = "('working', 'drop', 'max_test', 'warmup', 'skill')"
SIDES = "side IS NULL OR side IN ('left', 'right')"
EXPOSURE_KINDS = "kind IN ('regular', 'hold', 'override', 'deload')"

ladder = sa.Table(
    "ladder",
    metadata,
    _id(),
    _created_at(),
    sa.Column("name", sa.Text, nullable=False, unique=True),
)

exercise = sa.Table(
    "exercise",
    metadata,
    _id(),
    _created_at(),
    sa.Column("name", sa.Text, nullable=False, unique=True),
    sa.Column("ladder_id", sa.Integer, sa.ForeignKey("ladder.id")),
    sa.Column("rung", sa.Integer),  # easiest first
    sa.Column("measure", sa.Text, nullable=False),
    sa.Column("laterality", sa.Text, nullable=False),
    sa.Column("bodyweight", sa.Boolean, nullable=False),
    sa.Column("big_jump", sa.Boolean, nullable=False),
    sa.Column("regions", sa.JSON, nullable=False),
    sa.Column("garmin_category", sa.Text),
    sa.Column("garmin_name", sa.Text),  # null: the generic category, with the name in the note
    sa.Column("garmin_weighted_name", sa.Text),
    sa.Column("garmin_aliases", sa.JSON, nullable=False),
    sa.Column("setup_note", sa.Text),
    sa.Column("setup_offset_s", sa.Integer, nullable=False),
    sa.Column("retired_at", sa.DateTime(timezone=True)),
    sa.CheckConstraint("measure IN ('reps', 'seconds')", name="measure"),
    sa.CheckConstraint(
        "laterality IN ('bilateral', 'unilateral', 'alternating')", name="laterality"
    ),
    sa.CheckConstraint("(ladder_id IS NULL) = (rung IS NULL)", name="rung"),
)

implement = sa.Table(
    "implement",
    metadata,
    _id(),
    _created_at(),
    sa.Column("name", sa.Text, nullable=False, unique=True),
    sa.Column("kind", sa.Text, nullable=False),
    sa.Column("unit", sa.Text),
    sa.CheckConstraint(
        "kind IN ('fixed_set', 'configurable', 'ordinal', 'equipment')", name="kind"
    ),
    sa.CheckConstraint(
        "kind NOT IN ('fixed_set', 'configurable') OR unit IN ('kg', 'lb')", name="unit"
    ),
)

implement_load = sa.Table(
    "implement_load",
    metadata,
    _id(),
    _created_at(),
    sa.Column("implement_id", sa.Integer, sa.ForeignKey("implement.id"), nullable=False),
    sa.Column("label", sa.Text, nullable=False),
    sa.Column("load", sa.Float),  # in the implement's unit; null for an ordinal one
    sa.Column("level", sa.Integer, nullable=False),
    sa.Column("base", sa.Boolean, nullable=False),  # never used without it: a vest's shell
    sa.Column("measured", sa.Boolean, nullable=False),
    sa.Column("retired_at", sa.DateTime(timezone=True)),
    sa.UniqueConstraint("implement_id", "label"),
    sa.CheckConstraint("load IS NULL OR load > 0", name="load"),
)

exercise_slot = sa.Table(
    "exercise_slot",
    metadata,
    _id(),
    sa.Column("exercise_id", sa.Integer, sa.ForeignKey("exercise.id"), nullable=False, index=True),
    sa.Column("implement_id", sa.Integer, sa.ForeignKey("implement.id"), nullable=False),
    sa.Column("count", sa.Integer, nullable=False),
    sa.CheckConstraint("count > 0", name="count"),
)

exercise_equipment = sa.Table(
    "exercise_equipment",
    metadata,
    _id(),
    sa.Column("exercise_id", sa.Integer, sa.ForeignKey("exercise.id"), nullable=False, index=True),
    sa.Column("implement_id", sa.Integer, sa.ForeignKey("implement.id"), nullable=False),
)

# The parameters of ADR 0007 for one exercise, effective-dated like target sets.
progression_params = sa.Table(
    "progression_params",
    metadata,
    _id(),
    _created_at(),
    sa.Column("exercise_id", sa.Integer, sa.ForeignKey("exercise.id"), nullable=False, index=True),
    sa.Column("effective_from", sa.Date, nullable=False),
    sa.Column("r_min", sa.Integer, nullable=False),
    sa.Column("r_max", sa.Integer, nullable=False),
    sa.Column("p", sa.Float, nullable=False),
    sa.Column("sessions_to_advance", sa.Integer, nullable=False),
    sa.Column("revert_margin", sa.Integer, nullable=False),
    sa.Column("jump_margin", sa.Integer, nullable=False),
    sa.Column("stall_exposures", sa.Integer, nullable=False),
    sa.Column("working_sets", sa.Integer, nullable=False),
    sa.Column("max_sets", sa.Integer, nullable=False),
    sa.CheckConstraint("r_min > 0 AND r_max >= r_min", name="range"),
    sa.CheckConstraint("p >= 0.02 AND p <= 0.10", name="p"),
)

# What progresses: two exercises of one ladder advance independently, and one exercise in two
# session types shares its history, so the history hangs from the track, not from either.
track = sa.Table(
    "track",
    metadata,
    _id(),
    _created_at(),
    sa.Column("name", sa.Text, nullable=False, unique=True),
    sa.Column("rule", sa.Text, nullable=False),
    sa.Column("exercise_id", sa.Integer, sa.ForeignKey("exercise.id"), nullable=False),
    sa.Column("start_load", sa.JSON, nullable=False),
    sa.CheckConstraint("rule IN ('double_progression', 'ladder', 'none')", name="rule"),
)

progression_hold = sa.Table(
    "progression_hold",
    metadata,
    _id(),
    _created_at(),
    sa.Column("track_id", sa.Integer, sa.ForeignKey("track.id"), nullable=False, index=True),
    sa.Column("from_day", sa.Date, nullable=False),
    sa.Column("reason", sa.Text, nullable=False),
    sa.Column("released_on", sa.Date),
)

session_type = sa.Table(
    "session_type",
    metadata,
    _id(),
    _created_at(),
    sa.Column("name", sa.Text, nullable=False, unique=True),
    sa.Column("weekdays", sa.JSON, nullable=False),  # 0 is Monday; suggests, never forces
    sa.Column("note", sa.Text),
    sa.Column("retired_at", sa.DateTime(timezone=True)),
)

session_template_item = sa.Table(
    "session_template_item",
    metadata,
    _id(),
    _created_at(),
    sa.Column(
        "session_type_id", sa.Integer, sa.ForeignKey("session_type.id"), nullable=False, index=True
    ),
    sa.Column("position", sa.Integer, nullable=False),
    sa.Column("track_id", sa.Integer, sa.ForeignKey("track.id"), nullable=False),
    sa.Column("set_type", sa.Text, nullable=False),
    sa.Column("segment", sa.Integer),  # items of one position are the segments of a drop set
    sa.Column("station", sa.Text),
    sa.Column("transition_note", sa.Text),
    sa.Column("note", sa.Text),
    sa.Column("removed_at", sa.DateTime(timezone=True)),
    sa.CheckConstraint(f"set_type IN {SET_TYPES}", name="set_type"),
    sa.CheckConstraint("(set_type = 'drop') = (segment IS NOT NULL)", name="segment"),
)

# What propose_session computed, kept until save_session accepts it (R8.19).
training_proposal = sa.Table(
    "training_proposal",
    metadata,
    _id(),
    _created_at(),
    sa.Column("proposed_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("day", sa.Date, nullable=False),
    sa.Column("request", sa.JSON, nullable=False),
    sa.Column("lines", sa.JSON, nullable=False),
)

planned_session = sa.Table(
    "planned_session",
    metadata,
    _id(),
    _created_at(),
    sa.Column("day", sa.Date, nullable=False, index=True),
    sa.Column("session_type_id", sa.Integer, sa.ForeignKey("session_type.id"), nullable=False),
    sa.Column("status", sa.Text, nullable=False),
    # What the user asked for, to compute it again when something it read changes (R8.20a).
    sa.Column("request", sa.JSON, nullable=False),
    sa.Column("garmin_workout_id", sa.BigInteger),  # on the watch, until it is deleted there
    sa.Column("removed_at", sa.DateTime(timezone=True)),
    sa.CheckConstraint("status IN ('saved', 'done')", name="status"),
)

prescription = sa.Table(
    "prescription",
    metadata,
    _id(),
    _created_at(),
    sa.Column(
        "planned_session_id",
        sa.Integer,
        sa.ForeignKey("planned_session.id"),
        nullable=False,
        index=True,
    ),
    sa.Column("position", sa.Integer, nullable=False),
    sa.Column("track_id", sa.Integer, sa.ForeignKey("track.id"), nullable=False),
    sa.Column("exercise_id", sa.Integer, sa.ForeignKey("exercise.id"), nullable=False),
    sa.Column("params_id", sa.Integer, sa.ForeignKey("progression_params.id"), nullable=False),
    sa.Column("set_type", sa.Text, nullable=False),
    sa.Column("segment", sa.Integer),
    sa.Column("kind", sa.Text, nullable=False),
    sa.Column("rule_outcome", sa.Text, nullable=False),
    sa.Column("rule_inputs", sa.JSON, nullable=False),  # the sessions and flags it came from (T2)
    sa.Column("override_reason", sa.Text),
    sa.Column("station", sa.Text),
    sa.Column("transition_note", sa.Text),
    sa.Column("note", sa.Text),
    sa.CheckConstraint(f"set_type IN {SET_TYPES}", name="set_type"),
    sa.CheckConstraint(EXPOSURE_KINDS, name="kind"),
    sa.CheckConstraint("kind <> 'override' OR override_reason IS NOT NULL", name="override"),
)

prescribed_set = sa.Table(
    "prescribed_set",
    metadata,
    _id(),
    sa.Column(
        "prescription_id", sa.Integer, sa.ForeignKey("prescription.id"), nullable=False, index=True
    ),
    sa.Column("round", sa.Integer, nullable=False),
    sa.Column("side", sa.Text),
    sa.Column("target", sa.Float, nullable=False),  # repetitions or seconds
    sa.Column("load", sa.JSON, nullable=False),
    sa.CheckConstraint(SIDES, name="side"),
    sa.CheckConstraint("target > 0", name="target"),
)

training_session = sa.Table(
    "training_session",
    metadata,
    _id(),
    _created_at(),
    sa.Column("day", sa.Date, nullable=False, index=True),
    sa.Column("kind", sa.Text, nullable=False),
    sa.Column("source", sa.Text, nullable=False),
    sa.Column("planned_session_id", sa.Integer, sa.ForeignKey("planned_session.id"), unique=True),
    sa.Column("garmin_activity_id", sa.BigInteger, unique=True),  # stored once (T6)
    sa.Column("logged_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("note", sa.Text),
    sa.CheckConstraint("kind IN ('strength')", name="kind"),
    sa.CheckConstraint("source IN ('manual', 'garmin')", name="source"),
    sa.CheckConstraint("(source = 'garmin') = (garmin_activity_id IS NOT NULL)", name="activity"),
)

# What Garmin returned, as it came: the audit trail of every set read (T5, T6).
garmin_snapshot = sa.Table(
    "garmin_snapshot",
    metadata,
    _id(),
    _created_at(),
    sa.Column("garmin_activity_id", sa.BigInteger, nullable=False, index=True),
    sa.Column("read_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("workout_ids", sa.JSON, nullable=False),
    sa.Column("payload", sa.JSON, nullable=False),
)

logged_set = sa.Table(
    "logged_set",
    metadata,
    _id(),
    _created_at(),
    sa.Column(
        "training_session_id",
        sa.Integer,
        sa.ForeignKey("training_session.id"),
        nullable=False,
        index=True,
    ),
    sa.Column("position", sa.Integer, nullable=False),  # of the exercise in the session
    sa.Column("track_id", sa.Integer, sa.ForeignKey("track.id"), nullable=False, index=True),
    sa.Column("exercise_id", sa.Integer, sa.ForeignKey("exercise.id"), nullable=False),
    sa.Column("prescribed_set_id", sa.Integer, sa.ForeignKey("prescribed_set.id")),
    sa.Column("set_type", sa.Text, nullable=False),
    sa.Column("kind", sa.Text, nullable=False),  # how the rules read it (§8.10)
    sa.Column("round", sa.Integer, nullable=False),
    sa.Column("side", sa.Text),
    sa.Column("reps", sa.Float),
    sa.Column("seconds", sa.Float),
    sa.Column("load", sa.JSON, nullable=False),
    sa.Column("rir", sa.Float),
    sa.Column("origin", sa.Text, nullable=False),
    sa.Column("garmin_set_index", sa.Integer),
    sa.Column("note", sa.Text),
    _superseded_by("logged_set"),
    sa.CheckConstraint(f"set_type IN {SET_TYPES}", name="set_type"),
    sa.CheckConstraint(EXPOSURE_KINDS, name="kind"),
    sa.CheckConstraint(SIDES, name="side"),
    sa.CheckConstraint("(reps IS NULL) <> (seconds IS NULL)", name="measure"),
    sa.CheckConstraint("rir IS NULL OR (rir >= 0 AND rir <= 10)", name="rir"),
    sa.CheckConstraint("origin IN ('manual', 'watch_planned', 'watch_confirmed')", name="origin"),
)

# Authorization (ADR 0005). Only a hash of each token is stored, so a copy of the database or
# of its replica grants nothing (R5.6). A family is one sign-in: every token rotated from it
# shares it, and a reused refresh token revokes the whole family (R5.5).
oauth_token = sa.Table(
    "oauth_token",
    metadata,
    sa.Column("token_hash", sa.Text, primary_key=True),
    _created_at(),
    sa.Column("kind", sa.Text, nullable=False),
    sa.Column("client_id", sa.Text, nullable=False),
    sa.Column("scopes", sa.JSON, nullable=False),
    sa.Column("resource", sa.Text, nullable=False),
    sa.Column("family", sa.Text, nullable=False, index=True),
    sa.Column("expires_at", sa.Integer, nullable=False),  # epoch seconds
    sa.Column("used_at", sa.Integer),  # set when a refresh token is rotated
    sa.CheckConstraint("kind IN ('access', 'refresh')", name="kind"),
)

# Runs and the training week (requirements §8.10) ------------------------------------------------

# The user's settings on the watch, by the day they start to count. Every limit in bpm comes from
# these; `highest_seen` is the highest rate recorded in a run.
heart_rate = sa.Table(
    "heart_rate",
    metadata,
    _id(),
    _created_at(),
    sa.Column("effective_from", sa.Date, nullable=False, unique=True),
    sa.Column("max_hr", sa.Integer, nullable=False),
    sa.Column("zone_2_top", sa.Integer, nullable=False),
    sa.Column("highest_seen", sa.Integer),
    sa.CheckConstraint("zone_2_top < max_hr AND max_hr <= 230", name="limits"),
)

# What usually goes on each weekday, until a week says otherwise. `session` is easy, long,
# intervals, strength:<type> or light:<type>.
week_pattern = sa.Table(
    "week_pattern",
    metadata,
    _id(),
    sa.Column("weekday", sa.Integer, nullable=False),
    sa.Column("position", sa.Integer, nullable=False),
    sa.Column("session", sa.Text, nullable=False),
    sa.UniqueConstraint("weekday", "position"),
    sa.CheckConstraint("weekday >= 0 AND weekday <= 6", name="weekday"),
)

# A day of a week the user saved: its sessions in order, or none for rest.
week_day = sa.Table(
    "week_day",
    metadata,
    sa.Column("day", sa.Date, primary_key=True),
    sa.Column("sessions", sa.JSON, nullable=False),
    sa.Column("saved_at", sa.DateTime(timezone=True), nullable=False),
)

planned_run = sa.Table(
    "planned_run",
    metadata,
    _id(),
    _created_at(),
    sa.Column("day", sa.Date, nullable=False, index=True),
    sa.Column("kind", sa.Text, nullable=False),
    sa.Column("outcome", sa.Text, nullable=False),
    sa.Column("plan", sa.JSON, nullable=False),  # as it was shown and sent
    sa.Column("garmin_workout_id", sa.BigInteger),
    sa.Column("removed_at", sa.DateTime(timezone=True)),
    sa.CheckConstraint("kind IN ('easy', 'long', 'intervals')", name="kind"),
)

run_log = sa.Table(
    "run_log",
    metadata,
    _id(),
    _created_at(),
    sa.Column("day", sa.Date, nullable=False, index=True),
    sa.Column("started_at", sa.Text, nullable=False),  # the watch's local time
    sa.Column("garmin_activity_id", sa.BigInteger, nullable=False, unique=True),
    sa.Column("planned_run_id", sa.Integer, sa.ForeignKey("planned_run.id"), unique=True),
    sa.Column("kind", sa.Text),  # null: none of the three; it counts only as distance
    sa.Column("distance_m", sa.Float, nullable=False),
    sa.Column("duration_s", sa.Float, nullable=False),
    sa.Column("main_s", sa.Float, nullable=False),
    sa.Column("avg_hr", sa.Integer),
    sa.Column("max_hr", sa.Integer),
    sa.Column("under_share", sa.Float),
    sa.Column("repeats", sa.Integer, nullable=False),
    sa.Column("as_planned", sa.Boolean(create_constraint=False)),
    sa.Column("one_off", sa.Boolean(create_constraint=False), nullable=False),
    sa.Column("chart", sa.JSON, nullable=False),  # the heart rate in a few dozen means
    sa.CheckConstraint("kind IS NULL OR kind IN ('easy', 'long', 'intervals')", name="kind"),
)

# What the watch says of each activity as a whole, read week by week when a person asks (R9.60).
garmin_activity = sa.Table(
    "garmin_activity",
    metadata,
    _id(),
    _created_at(),
    sa.Column("garmin_activity_id", sa.BigInteger, nullable=False, unique=True),
    sa.Column("day", sa.Date, nullable=False, index=True),
    sa.Column("started_at", sa.Text, nullable=False),  # the watch's local time
    sa.Column("kind", sa.Text, nullable=False),
    sa.Column("name", sa.Text, nullable=False),
    sa.Column("duration_s", sa.Float, nullable=False),
    sa.Column("distance_m", sa.Float, nullable=False),
    sa.Column("kcal", sa.Integer),
    sa.Column("avg_hr", sa.Integer),
    sa.Column("max_hr", sa.Integer),
    sa.CheckConstraint("kind IN ('strength', 'run', 'walk', 'other')", name="kind"),
)

garmin_week = sa.Table(
    "garmin_week",
    metadata,
    sa.Column("monday", sa.Date, primary_key=True),
    sa.Column("read_at", sa.DateTime(timezone=True), nullable=False),
)

# What goes with what, what is bought and how often, as the user decided it (R9.68). The product
# ids are lists: "burger" may be three products.
diet_rule = sa.Table(
    "diet_rule",
    metadata,
    _id(),
    _created_at(),
    sa.Column("kind", sa.Text, nullable=False),
    sa.Column("words", sa.Text, nullable=False),
    sa.Column("product_ids", sa.JSON, nullable=False),
    sa.Column("with_words", sa.Text, nullable=False),
    sa.Column("with_ids", sa.JSON, nullable=False),
    sa.Column("times", sa.Integer, nullable=False),
    sa.Column("weekdays", sa.JSON, nullable=False),  # Monday is 0
    sa.Column("meals", sa.JSON, nullable=False),
    sa.Column("enabled", sa.Boolean(create_constraint=False), nullable=False),
    sa.Column("removed_at", sa.DateTime(timezone=True)),
    sa.CheckConstraint(
        "kind IN ('needs', 'apart', 'same', 'always', 'home', 'unused', 'at_least', 'at_most', "
        "'eat_out')",
        name="kind",
    ),
)
