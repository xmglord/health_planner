"""Restore test, step 2: the restored copy has the same revision and rows as the seeded one."""

import json
import sys
from pathlib import Path

import sqlalchemy as sa

from health_planner.db import schema as t

expected = json.loads(Path("/out/expected.json").read_text())
engine = sa.create_engine("sqlite:////out/restored.db")
with engine.connect() as conn:
    counts = {
        name: conn.execute(sa.select(sa.func.count()).select_from(table)).scalar_one()
        for name, table in t.metadata.tables.items()
    }
    revision = conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalar_one()
    integrity = conn.execute(sa.text("PRAGMA integrity_check")).scalar_one()
problems = []
if integrity != "ok":
    problems.append(f"integrity_check: {integrity}")
if revision != expected["revision"]:
    problems.append(f"revision {revision} != {expected['revision']}")
for name, count in expected["counts"].items():
    if counts.get(name) != count:
        problems.append(f"{name}: {counts.get(name)} rows restored, {count} written")
print("\n".join(problems) or f"restore ok: revision {revision}, {sum(counts.values())} rows")
sys.exit(1 if problems else 0)
