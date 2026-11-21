"""The database as it stood at the start of a labelled day (R6.2, R6.4, amended 2026-11-21).

The import is cut at that day: the catalog without the products first seen that day, the target
sets in effect, and the days, legacy summaries and weigh-ins before it, so the day itself starts
empty and open. Stock is only what the label says a turn depends on, as opening balances at the
day's start; the rest is zero. The day's own plan and other setup are written by the runner
through the tools, like every labelled write.
"""

from datetime import UTC, time
from zoneinfo import ZoneInfo

import sqlalchemy as sa

from evaluation.labels import DayLabel, LabelError
from health_planner.db import schema as t
from health_planner.domain.stock import as_stock
from health_planner.domain.units import Quantity
from health_planner.importer.apply import domain_rows, write_rows
from health_planner.importer.run import Plan
from health_planner.service.day_view import to_product


def seed(
    engine: sa.Engine, plan: Plan, label: DayLabel, time_zone: ZoneInfo, cutoff: time
) -> dict[str, int]:
    """Writes the seed into an empty database and returns each product's id by its catalog
    name, the name the labels use."""
    start = label.start(time_zone, cutoff)
    by_name = {r.columns["name"]: r.sheet_name for r in plan.products}
    missing = sorted(label.new_products - set(by_name))
    if missing:
        raise LabelError(f"{label.day}: new_products not in the import: {missing}")
    with engine.begin() as conn:
        if domain_rows(conn):
            raise LabelError("the seed needs an empty database")
        by_sheet = write_rows(
            conn,
            plan,
            label.day,
            start.astimezone(UTC),
            before=label.day,
            exclude=frozenset(by_name[n] for n in label.new_products),
        )
        ids = {r.columns["name"]: by_sheet[r.sheet_name] for r in plan.products
               if r.sheet_name in by_sheet}  # fmt: skip
        for name, (value, unit) in sorted(label.stock_before.items()):
            if name not in ids:
                raise LabelError(f"{label.day}: stock_before names {name!r}, not in the catalog")
            row = conn.execute(sa.select(t.product).where(t.product.c.id == ids[name])).one()
            quantity = as_stock(to_product(row).conversions, Quantity(value, unit, "as_sold"))
            conn.execute(
                sa.insert(t.inventory_movement).values(
                    product_id=ids[name],
                    kind="opening_balance",
                    quantity=quantity,
                    occurred_at=start.astimezone(UTC),
                    note="evaluation seed",
                )
            )
    return ids
