"""entry removal and pending corrections

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-20 22:00:00

correct_entry with `remove` supersedes an entry with nothing (requirements §2.4). superseded_by
needs a successor row, so a removal is its own column; the row stays for audit (I8).

A proposed correction (propose_product with `supersedes`) must remember which product it corrects
and why until it is confirmed; only then does the old product get superseded_by and its reason.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


REASONS = "('transcription_error', 'label_changed', 'missing_value')"


def upgrade() -> None:
    with op.batch_alter_table("product", schema=None) as batch_op:
        batch_op.add_column(sa.Column("corrects_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("correction_reason", sa.Text(), nullable=True))
        batch_op.create_foreign_key(
            "fk_product_corrects_id_product", "product", ["corrects_id"], ["id"]
        )
        batch_op.create_check_constraint(
            "correction_reason",
            f"correction_reason IS NULL OR correction_reason IN {REASONS}",
        )
        batch_op.create_check_constraint(
            "correction", "(corrects_id IS NULL) = (correction_reason IS NULL)"
        )
    with op.batch_alter_table("intake_entry", schema=None) as batch_op:
        batch_op.add_column(sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.create_check_constraint(
            "superseded_or_removed", "superseded_by IS NULL OR removed_at IS NULL"
        )


def downgrade() -> None:
    with op.batch_alter_table("intake_entry", schema=None) as batch_op:
        batch_op.drop_constraint(op.f("ck_intake_entry_superseded_or_removed"), type_="check")
        batch_op.drop_column("removed_at")
    with op.batch_alter_table("product", schema=None) as batch_op:
        batch_op.drop_constraint(op.f("ck_product_correction"), type_="check")
        batch_op.drop_constraint(op.f("ck_product_correction_reason"), type_="check")
        batch_op.drop_constraint(op.f("fk_product_corrects_id_product"), type_="foreignkey")
        batch_op.drop_column("correction_reason")
        batch_op.drop_column("corrects_id")
