"""entry pieces

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-03 12:00:00

A product counted in pieces can be logged with its measured weight and the whole pieces eaten
(R2.18): the weight gives the values, the pieces the stock that leaves. The entry keeps the
pieces, so the stock movement can be audited against it and the measured weight a piece can be
reported back (R2.19).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("intake_entry", schema=None) as batch_op:
        batch_op.add_column(sa.Column("pieces", sa.Float, nullable=True))
        batch_op.create_check_constraint("pieces", "pieces IS NULL OR pieces > 0")


def downgrade() -> None:
    # Refused rather than dropping: the movements would stay right, but which entries counted
    # whole pieces, and the measured piece weights, would be lost without a trace.
    counted = (
        op.get_bind()
        .execute(sa.text("SELECT count(*) FROM intake_entry WHERE pieces IS NOT NULL"))
        .scalar_one()
    )
    if counted:
        raise RuntimeError(f"{counted} entries record pieces; downgrading would drop them")
    with op.batch_alter_table("intake_entry", schema=None) as batch_op:
        batch_op.drop_constraint(op.f("ck_intake_entry_pieces"), type_="check")
        batch_op.drop_column("pieces")
