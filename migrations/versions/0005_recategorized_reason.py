"""recategorized reason

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-21 00:30:00

S2 step 5 marks a product the user can no longer buy as one_off. A category is a product field,
and products are never edited in place (I8), so the change is a correction with its own reason:
`recategorized` changes nothing but the category, keeps history, and moves stock and plans to
the new row like `label_changed`.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD = "('transcription_error', 'label_changed', 'missing_value')"
NEW = "('transcription_error', 'label_changed', 'missing_value', 'recategorized')"


def _reasons(values: str) -> None:
    with op.batch_alter_table("product", schema=None) as batch_op:
        batch_op.drop_constraint(op.f("ck_product_supersede_reason"), type_="check")
        batch_op.drop_constraint(op.f("ck_product_correction_reason"), type_="check")
        batch_op.create_check_constraint(
            "supersede_reason", f"supersede_reason IS NULL OR supersede_reason IN {values}"
        )
        batch_op.create_check_constraint(
            "correction_reason", f"correction_reason IS NULL OR correction_reason IN {values}"
        )


def upgrade() -> None:
    _reasons(NEW)


def downgrade() -> None:
    _reasons(OLD)
