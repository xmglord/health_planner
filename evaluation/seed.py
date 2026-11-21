"""The database as it stood at the start of a labelled day (R6.2, R6.4, amended 2026-11-21).

The import is cut at that day: the catalog without the products first seen that day, plus those
on hand that day that the sheets lost since (`products_before`, values from the chat), the target
sets in effect, and the days, legacy summaries and weigh-ins before it, so the day itself starts
empty and open. Stock opens at the day's start: what the label states, from the chat, and for
any other product in the setup's plans exactly what those plans need, so the day can be eaten
without a negative stock and no figure comes from outside the chat or the plan (decided
2026-11-21 after the pilot). The day's own plan and other setup are written by the runner
through the tools, like every labelled write.
"""

from datetime import UTC, time
from zoneinfo import ZoneInfo

import sqlalchemy as sa

from evaluation.labels import DayLabel, LabelError
from health_planner.api import models
from health_planner.db import schema as t
from health_planner.domain.stock import as_stock
from health_planner.domain.units import Quantity
from health_planner.importer.apply import domain_rows, write_rows
from health_planner.importer.run import Plan
from health_planner.service import catalog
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
        for raw in label.products_before:  # through the catalog's own checks
            name = raw["fields"]["name"]
            if name in ids:
                raise LabelError(f"{label.day}: products_before names {name!r}, already imported")
            fields = models.ProductFields(**raw["fields"])
            proposed = catalog.propose_product(
                conn, fields, raw["source"], raw.get("source_detail"), None, None
            )
            catalog.confirm_product(conn, proposed.product.id, label.day, start)
            ids[name] = proposed.product.id
        opening: dict[str, float] = {}
        for name, (value, unit) in sorted(label.stock_before.items()):
            if name not in ids:
                raise LabelError(f"{label.day}: stock_before names {name!r}, not in the catalog")
            row = conn.execute(sa.select(t.product).where(t.product.c.id == ids[name])).one()
            opening[name] = as_stock(to_product(row).conversions, Quantity(value, unit, "as_sold"))
        for name, quantity in planned_need(conn, label, ids).items():
            opening.setdefault(name, quantity)
        for name, quantity in sorted(opening.items()):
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


def planned_need(conn: sa.Connection, label: DayLabel, ids: dict[str, int]) -> dict[str, float]:
    """What the setup's plans take from the pantry, per product, in its stock unit as sold."""
    need: dict[str, float] = {}
    for write in label.setup:
        if write.tool != "save_plan":
            continue
        for item in write.args.get("items", []):
            name = item.get("product_id")
            if not isinstance(name, str) or name not in ids:
                continue
            row = conn.execute(sa.select(t.product).where(t.product.c.id == ids[name])).one()
            q = item["quantity"]
            need[name] = need.get(name, 0.0) + as_stock(
                to_product(row).conversions, Quantity(q["value"], q["unit"], q.get("state"))
            )
    return need
