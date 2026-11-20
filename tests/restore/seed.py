"""Restore test, step 1: run under Litestream, migrate, write synthetic rows, record what exists.

Executed by scripts/restore_test.sh inside the runtime image; never against production data.
"""

import json
import os
import sys
from pathlib import Path

import sqlalchemy as sa
from alembic import command
from alembic.config import Config

from health_planner.db import schema as t
from health_planner.db.engine import create_engine

CATALOG = json.loads(Path("/vectors/catalog.json").read_text())["products"]

command.upgrade(Config("/app/alembic.ini"), "head")
engine = create_engine(os.environ["DATABASE_URL"])
with engine.begin() as conn:
    for p in CATALOG.values():
        row = (
            {k: v for k, v in p.items() if k != "nutrients"}
            | p["nutrients"]
            | {"status": "confirmed"}
        )
        conn.execute(sa.insert(t.product).values(**row))
    conn.execute(sa.insert(t.day).values(date=sa.func.date("2026-11-16"), planned_type="rest"))
with engine.connect() as conn:
    counts = {
        name: conn.execute(sa.select(sa.func.count()).select_from(table)).scalar_one()
        for name, table in t.metadata.tables.items()
    }
    revision = conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalar_one()
Path("/out/expected.json").write_text(json.dumps({"counts": counts, "revision": revision}))
print("seeded", counts["product"], "products", file=sys.stderr)
