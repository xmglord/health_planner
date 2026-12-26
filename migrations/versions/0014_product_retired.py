"""product retired

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-26 19:30:00

A product can leave the catalog (R9.50). Its row stays: past days are totalled from it.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("product", sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("product", "retired_at")
