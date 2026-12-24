"""plan prepared and adjusted

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-24 18:00:00

A meal can be weighed hours before it is eaten (R9.17). The plan line keeps what the scale said
next to what was planned, so eating it later needs no scale and the plan stays as it was made.
A meal still to be weighed can be cut after eating more than planned (R9.20); that amount is also
kept apart, so the first plan can be put back.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("plan_item", schema=None) as batch_op:
        batch_op.add_column(sa.Column("prepared_quantity", sa.Float, nullable=True))
        batch_op.add_column(sa.Column("prepared_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("adjusted_quantity", sa.Float, nullable=True))
        batch_op.add_column(sa.Column("adjusted_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.create_check_constraint(
            "adjusted", "adjusted_quantity IS NULL OR adjusted_quantity > 0"
        )
        batch_op.create_check_constraint(
            "prepared", "prepared_quantity IS NULL OR prepared_quantity > 0"
        )


def downgrade() -> None:
    # What was eaten is in intake_entry; only the weights and cuts of meals still waiting are lost.
    with op.batch_alter_table("plan_item", schema=None) as batch_op:
        batch_op.drop_constraint(op.f("ck_plan_item_prepared"), type_="check")
        batch_op.drop_constraint(op.f("ck_plan_item_adjusted"), type_="check")
        batch_op.drop_column("adjusted_at")
        batch_op.drop_column("adjusted_quantity")
        batch_op.drop_column("prepared_at")
        batch_op.drop_column("prepared_quantity")
