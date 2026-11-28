"""products per 100 g or 100 ml

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-28 12:00:00

The catalog stores a label on a basis of 100 g or 100 ml, as Mexican labels print it (decided by
the user, 2026-11-28). A label printed per portion, as imported ones are, is converted by the
server, never by the model (R4.12), and the printed basis is kept in `printed_basis_quantity` and
`printed_basis_unit`. A basis in pieces (a generic egg) stays as it is.

Existing rows on another gram or millilitre basis are rescaled in place. Every value per gram
stays the same, so no total changes; the old basis is what the new columns keep (I8).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NUTRIENTS = (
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
PRODUCT = sa.table(
    "product",
    *(sa.column(n, sa.Float) for n in NUTRIENTS),
    sa.column("basis_quantity", sa.Float),
    sa.column("basis_unit", sa.Text),
    sa.column("printed_basis_quantity", sa.Float),
    sa.column("printed_basis_unit", sa.Text),
)
c = PRODUCT.c


def upgrade() -> None:
    with op.batch_alter_table("product", schema=None) as batch_op:
        batch_op.add_column(sa.Column("printed_basis_quantity", sa.Float, nullable=True))
        batch_op.add_column(sa.Column("printed_basis_unit", sa.Text, nullable=True))
    op.execute(
        PRODUCT.update()
        .where(c.basis_unit.in_(("g", "ml")), c.basis_quantity != 100)
        .values(
            {n: c[n] * 100.0 / c.basis_quantity for n in NUTRIENTS}
            | {
                "printed_basis_quantity": c.basis_quantity,
                "printed_basis_unit": c.basis_unit,
                "basis_quantity": 100.0,
            }
        )
    )


def downgrade() -> None:
    op.execute(
        PRODUCT.update()
        .where(c.printed_basis_quantity.is_not(None))
        .values(
            {n: c[n] * c.printed_basis_quantity / 100.0 for n in NUTRIENTS}
            | {"basis_quantity": c.printed_basis_quantity}
        )
    )
    with op.batch_alter_table("product", schema=None) as batch_op:
        batch_op.drop_column("printed_basis_unit")
        batch_op.drop_column("printed_basis_quantity")
