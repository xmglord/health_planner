"""plan removed_at

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-20 23:30:00

save_plan replaces a day's pending plan, save_plan_template replaces a menu, and confirm_planned
drops a line the user did not eat ("the bread line is dropped", S1 step 3). None of these has a
one-to-one successor row, so, as for intake entries (0003), the row gets `removed_at` and stays
for audit (I8).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("plan_item", "plan_template_item")


def upgrade() -> None:
    for table in TABLES:
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.add_column(sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True))
            batch_op.create_check_constraint(
                "superseded_or_removed", "superseded_by IS NULL OR removed_at IS NULL"
            )


def downgrade() -> None:
    for table in TABLES:
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.drop_constraint(op.f(f"ck_{table}_superseded_or_removed"), type_="check")
            batch_op.drop_column("removed_at")
