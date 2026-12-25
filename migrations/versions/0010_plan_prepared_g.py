"""plan prepared grams

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-24 19:00:00

Eggs, bread and avocado are planned in pieces and weighed in grams. A line left ready keeps both,
as an entry does (R2.18): the grams are what is eaten and the pieces are what leaves the pantry.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("plan_item", schema=None) as batch_op:
        batch_op.add_column(sa.Column("prepared_g", sa.Float, nullable=True))
        batch_op.create_check_constraint("prepared_g", "prepared_g IS NULL OR prepared_g > 0")


def downgrade() -> None:
    with op.batch_alter_table("plan_item", schema=None) as batch_op:
        batch_op.drop_constraint(op.f("ck_plan_item_prepared_g"), type_="check")
        batch_op.drop_column("prepared_g")
