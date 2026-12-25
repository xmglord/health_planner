"""weigh in removed

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-24 20:30:00

A weight typed wrong can be corrected (R2.21). As everywhere else, the wrong row is marked and
kept: the correction is a new row.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("body_measurement", schema=None) as batch_op:
        batch_op.add_column(sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    # Without the mark a wrong weight would come back as another weigh-in of its day.
    op.execute("DELETE FROM body_measurement WHERE removed_at IS NOT NULL")
    with op.batch_alter_table("body_measurement", schema=None) as batch_op:
        batch_op.drop_column("removed_at")
