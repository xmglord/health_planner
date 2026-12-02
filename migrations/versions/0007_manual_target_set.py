"""manual target set

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-02 12:00:00

Only the import wrote target sets. A set the operator writes by hand, with a reason recorded in
`inputs`, gets its own method so it is never mistaken for an imported or estimated one: the
temporary protein block (2026-12-02) and the set that restores the values after it.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD = "('imported', 'estimated', 'respread')"
NEW = "('imported', 'estimated', 'respread', 'manual')"


def _methods(values: str) -> None:
    with op.batch_alter_table("target_set", schema=None) as batch_op:
        batch_op.drop_constraint(op.f("ck_target_set_method"), type_="check")
        batch_op.create_check_constraint("method", f"method IN {values}")


def upgrade() -> None:
    _methods(NEW)


def downgrade() -> None:
    # Refused rather than deleting: a manual set holds targets in force, and a rollback should not
    # drop them silently. Remove them by hand first if the rollback is really meant.
    manual = (
        op.get_bind()
        .execute(sa.text("SELECT count(*) FROM target_set WHERE method = 'manual'"))
        .scalar_one()
    )
    if manual:
        raise RuntimeError(f"{manual} manual target sets exist; remove them before downgrading")
    _methods(OLD)
