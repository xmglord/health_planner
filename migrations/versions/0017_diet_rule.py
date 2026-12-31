"""diet rule

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-31 16:00:00

The user's own rules of the diet plan (R9.68): a table of its own, because none of it is a fact of
a product.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "diet_rule",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("words", sa.Text(), nullable=False),
        sa.Column("product_ids", sa.JSON(), nullable=False),
        sa.Column("with_words", sa.Text(), nullable=False),
        sa.Column("with_ids", sa.JSON(), nullable=False),
        sa.Column("times", sa.Integer(), nullable=False),
        sa.Column("weekdays", sa.JSON(), nullable=False),
        sa.Column("meals", sa.JSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(create_constraint=False), nullable=False),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "kind IN ('needs', 'apart', 'same', 'always', 'home', 'unused', 'at_least', "
            "'at_most', 'eat_out')",
            name=op.f("ck_diet_rule_kind"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_diet_rule")),
    )


def downgrade() -> None:
    op.drop_table("diet_rule")
