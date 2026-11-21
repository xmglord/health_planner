"""`--apply` (R4.2, R4.7): everything the dry run planned, written in one transaction.

It refuses a plan with any `needs_decision`, a recount with a blocking row, a cutover that is not
after every imported day, and a database holding any domain row. Every table of the schema is
domain except the OAuth tokens; Alembic's and Litestream's tables are not in the schema, so they
never count. An earlier import is refused like any other row: the import runs once.

Products go through `propose_product` and `confirm_product`, so the catalog's checks hold for
imported rows (architecture §2). Opening balances are dated at the start of the cutover day,
its cutoff in the configured time zone; a count of zero writes no movement, since stock with no
movements is already zero (I7).
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

import sqlalchemy as sa

from health_planner.api import models
from health_planner.db import schema as t
from health_planner.importer.recount import Recount
from health_planner.importer.run import Plan
from health_planner.service.catalog import confirm_product, propose_product
from health_planner.service.writes import inserted_id

NOT_DOMAIN = {t.oauth_token.name}
PRODUCT_FIELDS = set(models.ProductFields.model_fields)


class ApplyError(Exception):
    pass


@dataclass(frozen=True)
class Applied:
    products: int
    confirmed: int
    days: int
    target_sets: int
    measurements: int
    opening_balances: int


def domain_rows(conn: sa.Connection) -> dict[str, int]:
    counts = {}
    for table in t.metadata.sorted_tables:
        if table.name in NOT_DOMAIN:
            continue
        n = conn.execute(sa.select(sa.func.count()).select_from(table)).scalar_one()
        if n:
            counts[table.name] = int(n)
    return counts


def check(plan: Plan, recount: Recount, cutover: date) -> None:
    if not plan.clean:
        raise ApplyError("the report has needs_decision rows; settle them first (R4.4)")
    if not recount.ready:
        raise ApplyError("the recount has blank or invalid counts; see the report (R4.7)")
    last = max([d.day for d in plan.days] + [m.day for m in plan.measurements], default=None)
    if last is not None and cutover <= last:
        raise ApplyError(f"the cutover {cutover} must come after the last imported day {last}")


def write_rows(
    conn: sa.Connection,
    plan: Plan,
    today: date,
    now: datetime,
    before: date | None = None,
    exclude: frozenset[str] = frozenset(),
) -> dict[str, int]:
    """The plan's rows, each product's id by its sheet name. With `before`, only what the
    database held at the start of that day: days and measurements before it and the target
    sets in effect by then, without the products in `exclude` (the evaluation's seed, R6.2)."""
    ids: dict[str, int] = {}
    for record in plan.products:
        if record.sheet_name in exclude:
            continue
        cols = record.columns
        fields = models.ProductFields.model_validate(
            {k: v for k, v in cols.items() if k in PRODUCT_FIELDS}
        )
        proposed = propose_product(conn, fields, cols["source"], cols["source_detail"], None, None)
        ids[record.sheet_name] = proposed.product.id
        if record.confirmed:
            confirm_product(conn, proposed.product.id, today, now)

    for d in plan.days:
        if before is not None and d.day >= before:
            continue
        conn.execute(
            sa.insert(t.day).values(
                date=d.day, actual_type=d.actual_type, flag_atypical=d.atypical, closed_at=now
            )
        )
        conn.execute(
            sa.insert(t.legacy_daily_summary).values(
                day=d.day, kcal=d.kcal, protein_g=d.protein_g, provenance="legacy_llm_total"
            )
        )

    for s in plan.target_sets:
        if before is not None and s.effective_from > before:
            continue
        set_id = inserted_id(
            conn.execute(
                sa.insert(t.target_set).values(
                    effective_from=s.effective_from, method="imported", accepted_at=now
                )
            )
        )
        for day_type, values in sorted(s.bounded.items()):
            conn.execute(
                sa.insert(t.target_by_day_type).values(
                    target_set_id=set_id, day_type=day_type, **values
                )
            )

    for m in plan.measurements:
        if before is not None and m.day >= before:
            continue
        conn.execute(
            sa.insert(t.body_measurement).values(
                day=m.day,
                measured_at=None,  # the sheets have no times (R4.11)
                weight_kg=m.weight_kg,
                fat_pct=m.fat_pct,
                muscle_pct=m.muscle_pct,
                visceral_fat=m.visceral_fat,
                condition=m.condition,
                counts_for_day=m.counts_for_day,
            )
        )
    return ids


def apply(
    engine: sa.Engine,
    plan: Plan,
    recount: Recount,
    cutover: date,
    time_zone: ZoneInfo,
    cutoff: time,
    now: datetime,
) -> Applied:
    check(plan, recount, cutover)
    # Stored in UTC like every other moment: SQLite keeps no offset.
    opening_at = datetime.combine(cutover, cutoff, tzinfo=time_zone).astimezone(UTC)
    with engine.begin() as conn:
        present = domain_rows(conn)
        if present:
            listed = ", ".join(f"{k} {v}" for k, v in sorted(present.items()))
            raise ApplyError(f"the database already holds domain rows ({listed}) (R4.2)")

        ids = write_rows(conn, plan, cutover, now)

        balances = 0
        for e in recount.entries:
            if e.stock:
                conn.execute(
                    sa.insert(t.inventory_movement).values(
                        product_id=ids[e.product],
                        kind="opening_balance",
                        quantity=e.stock,
                        occurred_at=opening_at,
                        note="recount at the cutover (R4.7)",
                    )
                )
                balances += 1

    return Applied(
        products=len(plan.products),
        confirmed=sum(1 for r in plan.products if r.confirmed),
        days=len(plan.days),
        target_sets=len(plan.target_sets),
        measurements=len(plan.measurements),
        opening_balances=balances,
    )
