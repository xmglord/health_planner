"""Everything about one diet day, computed on read (I1): get_day and every DayState."""

from collections import defaultdict
from datetime import date
from typing import Any, Literal

import sqlalchemy as sa

from health_planner.api import models
from health_planner.db import schema as t
from health_planner.domain.totals import (
    NUTRIENTS,
    FreeItem,
    Item,
    Product,
    ProductItem,
    Target,
    day_total,
    item_values,
)
from health_planner.domain.units import ProductConversions, Quantity, round_half_up
from health_planner.service.weight_trend import moving_average

SUBTOTAL_NUTRIENTS = ("kcal", "protein_g", "fat_g", "carbs_g")


def resolve_product(conn: sa.Connection, product_id: int) -> sa.Row[Any]:
    """The product an entry counts with: a transcription error resolves to its fix (R2.13)."""
    row = conn.execute(sa.select(t.product).where(t.product.c.id == product_id)).one()
    while row.superseded_by is not None and row.supersede_reason in (
        "transcription_error",
        "missing_value",
    ):
        row = conn.execute(sa.select(t.product).where(t.product.c.id == row.superseded_by)).one()
    return row


def to_product(row: sa.Row[Any]) -> Product:
    conversions = ProductConversions(
        unit=row.unit,
        basis_quantity=row.basis_quantity,
        basis_unit=row.basis_unit,
        basis_state=row.basis_state,
        piece_weight_g=row.piece_weight_g,
        density_g_per_ml=row.density_g_per_ml,
        yield_ratio=row.yield_ratio,
        package_quantity=row.package_quantity,
    )
    return Product(conversions, {n: getattr(row, n) for n in NUTRIENTS})


def to_item(entry: sa.Row[Any], product: sa.Row[Any] | None) -> Item:
    quantity = Quantity(entry.quantity, entry.unit, entry.quantity_state)
    if product is not None:
        return ProductItem(to_product(product), quantity, entry.provenance)
    nutrients = {
        "kcal": entry.free_kcal,
        "protein_g": entry.free_protein_g,
        "fat_g": entry.free_fat_g,
        "carbs_g": entry.free_carbs_g,
    }
    return FreeItem(quantity, entry.provenance, nutrients)


def target_for(conn: sa.Connection, day: date, day_type: str | None) -> models.Target | None:
    if day_type is None:
        return None
    row = conn.execute(
        sa.select(t.target_by_day_type)
        .join(t.target_set, t.target_set.c.id == t.target_by_day_type.c.target_set_id)
        .where(t.target_set.c.effective_from <= day, t.target_by_day_type.c.day_type == day_type)
        .order_by(t.target_set.c.effective_from.desc(), t.target_set.c.id.desc())
        .limit(1)
    ).one_or_none()
    if row is None:
        return None
    return models.Target(
        kcal=row.kcal,
        protein_g=row.protein_g,
        protein_g_max=row.protein_g_max,
        fat_g_min=row.fat_g_min,
    )


def _subtotal(items: list[Item]) -> dict[str, float | None]:
    totals = day_total(items, None).totals
    return {n: totals[n].value for n in SUBTOTAL_NUTRIENTS}


def planned_quantity(line: sa.Row[Any]) -> float | None:
    """The plan as it stands: what an adjustment left, else what was first planned."""
    value: float | None = (
        line.quantity if line.adjusted_quantity is None else line.adjusted_quantity
    )
    return value


def day_view(conn: sa.Connection, day: date) -> models.DayView:
    day_row = conn.execute(sa.select(t.day).where(t.day.c.date == day)).one_or_none()
    planned = day_row.planned_type if day_row else None
    actual = day_row.actual_type if day_row else None
    effective = actual or planned

    entry_rows = conn.execute(
        sa.select(t.intake_entry)
        .where(
            t.intake_entry.c.day == day,
            t.intake_entry.c.superseded_by.is_(None),
            t.intake_entry.c.removed_at.is_(None),
        )
        .order_by(t.intake_entry.c.logged_at, t.intake_entry.c.id)
    ).all()
    items: list[Item] = []
    entries: list[models.Entry] = []
    for e in entry_rows:
        product = resolve_product(conn, e.product_id) if e.product_id is not None else None
        item = to_item(e, product)
        values, _, _ = item_values(item)
        items.append(item)
        entries.append(
            models.Entry(
                id=e.id,
                meal=e.meal,
                logged_at=e.logged_at,
                product_id=product.id if product is not None else None,
                name=product.name if product is not None else e.free_item_name,
                quantity=e.quantity,
                unit=e.unit,
                quantity_state=e.quantity_state,
                pieces=e.pieces,
                provenance=e.provenance,
                confidence=e.confidence,
                price=e.price,
                occasion=e.occasion,
                plan_item_id=e.plan_item_id,
                nutrients=values,
            )
        )

    target = target_for(conn, day, effective)
    domain_target = None
    if target is not None:
        kcal, protein, protein_max = target.kcal, target.protein_g, target.protein_g_max
        if kcal is not None and protein is not None and protein_max is not None:
            domain_target = Target(kcal, protein, protein_max)
    total = day_total(items, domain_target)

    confirmed_plan_ids = {e.plan_item_id for e in entry_rows if e.plan_item_id is not None}
    meals_with_entries = {e.meal for e in entry_rows}
    plan: list[models.PlanItem] = []
    plan_rows = conn.execute(
        sa.select(t.plan_item, t.product.c.name.label("product_name"))
        .outerjoin(t.product, t.product.c.id == t.plan_item.c.product_id)
        .where(
            t.plan_item.c.day == day,
            t.plan_item.c.superseded_by.is_(None),
            t.plan_item.c.removed_at.is_(None),
        )
        .order_by(t.plan_item.c.planned_time, t.plan_item.c.id)
    ).all()
    planned_items: dict[str, list[Item]] = defaultdict(list)
    for p in plan_rows:
        quantity = planned_quantity(p)
        line_values: dict[str, float | None] | None = None
        piece_weight_g: float | None = None
        if p.product_id is not None and quantity is not None and p.unit is not None:
            planned_product = to_product(resolve_product(conn, p.product_id))
            if p.unit == "piece" and planned_product.conversions.unit == "piece":
                piece_weight_g = planned_product.conversions.piece_weight_g
            planned_item = ProductItem(
                planned_product,
                Quantity(quantity, p.unit, None),
                "weighed",
            )
            planned_items[p.meal].append(planned_item)
            line_values = _subtotal([planned_item])
        status: Literal["confirmed", "replaced", "pending"]
        if p.id in confirmed_plan_ids:
            status = "confirmed"
        elif p.placeholder_text is not None and p.meal in meals_with_entries:
            status = "replaced"  # "eating out, log the real thing" was logged
        else:
            status = "pending"
        plan.append(
            models.PlanItem(
                id=p.id,
                meal=p.meal,
                planned_time=p.planned_time,
                product_id=p.product_id,
                product_name=p.product_name,
                quantity=quantity,
                unit=p.unit,
                placeholder_text=p.placeholder_text,
                status=status,
                prepared_quantity=p.prepared_quantity,
                prepared_g=p.prepared_g,
                piece_weight_g=piece_weight_g,
                adjusted_from=None if p.adjusted_quantity is None else p.quantity,
                nutrients=line_values,
            )
        )

    by_meal: dict[str, list[Item]] = defaultdict(list)
    by_occasion: dict[str, list[Item]] = defaultdict(list)
    for e, item in zip(entry_rows, items, strict=True):
        by_meal[e.meal].append(item)
        if e.occasion:
            by_occasion[e.occasion].append(item)

    weigh_ins = [
        models.WeighIn(
            id=w.id,
            measured_at=w.measured_at,
            weight_kg=w.weight_kg,
            fat_pct=w.fat_pct,
            muscle_pct=w.muscle_pct,
            visceral_fat=w.visceral_fat,
            condition=w.condition,
            counts_for_day=w.counts_for_day,
        )
        for w in conn.execute(
            sa.select(t.body_measurement)
            .where(t.body_measurement.c.day == day, t.body_measurement.c.removed_at.is_(None))
            .order_by(t.body_measurement.c.measured_at, t.body_measurement.c.id)
        ).all()
    ]

    b = t.body_measurement
    before = conn.execute(
        sa.select(b)
        .where(b.c.day < day, b.c.counts_for_day.is_(True))
        .order_by(b.c.day.desc(), b.c.id.desc())
        .limit(1)
    ).one_or_none()
    previous = (
        models.PreviousWeighIn(
            day=before.day,
            weight_kg=before.weight_kg,
            fat_pct=before.fat_pct,
            muscle_pct=before.muscle_pct,
            visceral_fat=before.visceral_fat,
        )
        if before is not None
        else None
    )
    counting = next((w for w in weigh_ins if w.counts_for_day), None)
    change = None
    if previous is not None and counting is not None:
        change = {
            m: (
                round_half_up(getattr(counting, m) - getattr(previous, m), 0.01)
                if getattr(counting, m) is not None and getattr(previous, m) is not None
                else None
            )
            for m in ("weight_kg", "fat_pct", "muscle_pct", "visceral_fat")
        }

    legacy = conn.execute(
        sa.select(t.legacy_daily_summary).where(t.legacy_daily_summary.c.day == day)
    ).one_or_none()
    # An imported day's intake is its legacy summary, kept apart from the computed totals (D9):
    # what remains against the target would compare the target with entries the day never had.
    remaining = (
        models.Remaining(kcal=None, protein_g=None, protein_g_to_max=None)
        if legacy is not None
        else models.Remaining(
            kcal=total.remaining_kcal,
            protein_g=total.remaining_protein_g,
            protein_g_to_max=total.remaining_protein_g_to_max,
        )
    )

    return models.DayView(
        day=day,
        closed=bool(day_row and day_row.closed_at is not None),
        day_type=models.DayType(planned=planned, actual=actual, effective=effective),
        target=target,
        totals={
            n: models.NutrientTotal(value=v.value, coverage_pct=v.coverage_pct)
            for n, v in total.totals.items()
        },
        energy_split=models.EnergySplit(
            measured=total.energy_measured_kcal, estimated=total.energy_estimated_kcal
        ),
        remaining=remaining,
        legacy_summary=(
            models.LegacySummary(
                kcal=legacy.kcal, protein_g=legacy.protein_g, provenance=legacy.provenance
            )
            if legacy is not None
            else None
        ),
        unconfirmed_plan=[p for p in plan if p.status == "pending"],
        assumptions=[
            models.Assumption(code=code, entry_id=entry_rows[i].id) for code, i in total.assumptions
        ],
        plan=plan,
        entries=entries,
        subtotals_by_meal={meal: _subtotal(group) for meal, group in by_meal.items()},
        subtotals_by_occasion={
            occasion: _subtotal(group) for occasion, group in by_occasion.items()
        },
        planned_by_meal={meal: _subtotal(group) for meal, group in planned_items.items()},
        weigh_ins=weigh_ins,
        previous_weigh_in=previous,
        change_since_previous=change,
        moving_average=moving_average(conn, day),
    )
