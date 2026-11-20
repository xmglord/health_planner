"""Alembic environment: migrations run against DATABASE_URL, from the schema's metadata."""

import os

from alembic import context
from sqlalchemy import create_engine

from health_planner.db.schema import metadata

url = os.environ.get("DATABASE_URL", "sqlite:////data/health_planner.db")


def run() -> None:
    engine = create_engine(url)
    with engine.connect() as connection:
        # render_as_batch lets SQLite alter tables by copying them (ADR 0003, portable SQL).
        context.configure(connection=connection, target_metadata=metadata, render_as_batch=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    context.configure(url=url, target_metadata=metadata, literal_binds=True, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    run()
