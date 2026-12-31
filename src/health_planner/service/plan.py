"""save_plan_template, save_plan, propose_plan and confirm_planned (requirements §2.3, §2.4;
R1.2, R1.6, R1.12, R2.8-R2.10).

A plan line is a product with a quantity, or a placeholder with no numbers. A line is pending
until an entry confirms it; replacing a plan removes only pending lines, never confirmed ones,
and keeps the removed rows for audit (I8). A projection totals the day as if the pending plan
were eaten, so the model never adds anything up (I2).
"""

import dataclasses
from datetime import date, datetime
from typing import Any, cast

import sqlalchemy as sa

from health_planner.api import models
from health_planner.db import schema as t
from health_planner.domain.errors import DomainError
from health_planner.domain.solver import SolveItem, solve_meal
from health_planner.domain.totals import (
    CORE_NUTRIENTS,
    FreeItem,
    Item,
    ProductItem,
    Target,
    day_total,
)
from health_planner.domain.units import Quantity, convert, convert_measured_pieces
from health_planner.service.day_view import (
    day_view,
    planned_quantity,
    resolve_product,
    target_for,
    to_item,
    to_product,
)
from health_planner.service.intake import (
    Policy,
    Prepared,
    current_product,
    prepare,
    write_prepared,
    write_warnings,
)
from health_planner.service.writes import day_state, notice, stock

SOLVABLE_UNITS = ("g", "ml", "piece")
FIXED_PORTION_UNITS = ("piece", "package")  # confirmed without a weight (R2.10)


# Reading the plan -----------------------------------------------------------------------------


def _live(table: sa.Table) -> list[sa.ColumnElement[bool]]:
    return [table.c.superseded_by.is_(None), table.c.removed_at.is_(None)]


def _confirmed_plan_ids() -> sa.Select[Any]:
    e = t.intake_entry
    return sa.select(e.c.plan_item_id).where(
        e.c.plan_item_id.is_not(None), e.c.superseded_by.is_(None), e.c.removed_at.is_(None)
    )


def pending_lines(conn: sa.Connection, day: date, meal: str | None = None) -> list[sa.Row[Any]]:
    p = t.plan_item
    where = [p.c.day == day, *_live(p), p.c.id.not_in(_confirmed_plan_ids())]
    if meal is not None:
        where.append(p.c.meal == meal)
    return list(conn.execute(sa.select(p).where(*where).order_by(p.c.planned_time, p.c.id)).all())


def amount(line: sa.Row[Any]) -> Quantity:
    """What will be eaten: what was weighed ahead, if it was, else what was planned."""
    prepared = line.prepared_quantity
    value = planned_quantity(line) if prepared is None else prepared
    if value is None:
        raise DomainError("invalid_argument", "a placeholder has no amount")
    return Quantity(value, line.unit, None)


def measured(line: sa.Row[Any]) -> Quantity:
    """What its nutrients come from: the grams, when pieces were weighed (R2.18)."""
    return amount(line) if line.prepared_g is None else Quantity(line.prepared_g, "g", None)


def _line_item(conn: sa.Connection, line: sa.Row[Any]) -> Item:
    product = resolve_product(conn, line.product_id)
    return ProductItem(to_product(product), measured(line), "weighed")


def _domain_target(target: models.Target | None) -> Target | None:
    if target is None or None in (target.kcal, target.protein_g, target.protein_g_max):
        return None
    return Target(target.kcal, target.protein_g, target.protein_g_max)  # type: ignore[arg-type]


def projected_state(
    conn: sa.Connection, day: date, without_meal: str | None, extra: list[Item]
) -> models.DayState:
    """The day as if its pending plan (minus `without_meal`) and `extra` were eaten."""
    view = day_view(conn, day)
    entries = [
        e
        for e in conn.execute(
            sa.select(t.intake_entry).where(t.intake_entry.c.day == day, *_live(t.intake_entry))
        ).all()
    ]
    items: list[Item] = []
    refs: list[dict[str, int]] = []
    for e in entries:
        product = resolve_product(conn, e.product_id) if e.product_id is not None else None
        items.append(to_item(e, product))
        refs.append({"entry_id": e.id})
    for line in pending_lines(conn, day):
        if line.product_id is None or line.meal == without_meal:
            continue
        items.append(_line_item(conn, line))
        refs.append({"plan_item_id": line.id})
    for index, item in enumerate(extra):
        items.append(item)
        refs.append({"item_index": index})
    total = day_total(items, _domain_target(view.target))
    return models.DayState(
        day=view.day,
        closed=view.closed,
        day_type=view.day_type,
        target=view.target,
        totals={
            n: models.NutrientTotal(value=v.value, coverage_pct=v.coverage_pct)
            for n, v in total.totals.items()
        },
        energy_split=models.EnergySplit(
            measured=total.energy_measured_kcal, estimated=total.energy_estimated_kcal
        ),
        remaining=models.Remaining(
            kcal=total.remaining_kcal,
            protein_g=total.remaining_protein_g,
            protein_g_to_max=total.remaining_protein_g_to_max,
        ),
        unconfirmed_plan=view.unconfirmed_plan,
        assumptions=[models.Assumption(code=code, **refs[i]) for code, i in total.assumptions],
    )


# Writing the plan -----------------------------------------------------------------------------


def _check_line(conn: sa.Connection, line: models.PlanLineIn) -> dict[str, Any]:
    """Validate one line and return its columns; the product must be confirmed (R1.8)."""
    if isinstance(line, models.Placeholder):
        return {
            "meal": line.meal,
            "planned_time": line.planned_time,
            "placeholder_text": line.text,
        }
    product = current_product(conn, line.product_id)
    q = line.quantity
    convert(to_product(product).conversions, Quantity(q.value, q.unit, q.state))
    return {
        "meal": line.meal,
        "planned_time": line.planned_time,
        "product_id": product.id,
        "quantity": q.value,
        "unit": q.unit,
        "note": line.note,
    }


def _template_lines(conn: sa.Connection, day_type: str) -> list[sa.Row[Any]]:
    p = t.plan_template_item
    return list(
        conn.execute(
            sa.select(p, t.product.c.name.label("product_name"))
            .outerjoin(t.product, t.product.c.id == p.c.product_id)
            .where(p.c.day_type == day_type, *_live(p))
            .order_by(p.c.meal, p.c.planned_time, p.c.id)
        ).all()
    )


def save_plan_template(
    conn: sa.Connection,
    day_type: str,
    lines: list[models.PlanLineIn],
    today: date,
    now: datetime,
) -> models.TemplateResult:
    columns = [_check_line(conn, line) for line in lines]
    p = t.plan_template_item
    conn.execute(sa.update(p).where(p.c.day_type == day_type, *_live(p)).values(removed_at=now))
    for c in columns:
        conn.execute(sa.insert(p).values(day_type=day_type, **c))
    rows = _template_lines(conn, day_type)
    items: list[Item] = [
        ProductItem(
            to_product(resolve_product(conn, r.product_id)),
            Quantity(r.quantity, r.unit, None),
            "weighed",
        )
        for r in rows
        if r.product_id is not None
    ]
    target = target_for(conn, today, day_type)
    total = day_total(items, _domain_target(target))
    return models.TemplateResult(
        day_type=day_type,
        items=[
            models.TemplateItem(
                id=r.id,
                meal=r.meal,
                planned_time=r.planned_time,
                product_id=r.product_id,
                product_name=r.product_name,
                quantity=r.quantity,
                unit=r.unit,
                placeholder_text=r.placeholder_text,
                note=r.note,
            )
            for r in rows
        ],
        totals={
            n: models.NutrientTotal(value=v.value, coverage_pct=v.coverage_pct)
            for n, v in total.totals.items()
        },
        target=target,
        remaining=models.Remaining(
            kcal=total.remaining_kcal,
            protein_g=total.remaining_protein_g,
            protein_g_to_max=total.remaining_protein_g_to_max,
        ),
    )


def _plan_warnings(projected: models.DayState) -> list[models.Notice]:
    warnings = []
    if projected.closed:
        warnings.append(notice("day_closed", f"{projected.day} had been closed"))
    to_max = projected.remaining.protein_g_to_max
    if to_max is not None and to_max < 0:
        warnings.append(
            notice(
                "over_protein_max",
                "eaten as planned, the day is above the protein ceiling",
                over_g=-to_max,
            )
        )
    return warnings


def save_plan(
    conn: sa.Connection,
    day: date,
    lines: list[models.PlanLineIn] | None,
    meal: str | None,
    planned_type: str | None,
    now: datetime,
) -> models.PlanResult:
    if lines is None and planned_type is None:
        raise DomainError("invalid_argument", "give items, a planned_type, or both")
    if planned_type is not None:
        exists = conn.execute(sa.select(t.day.c.id).where(t.day.c.date == day)).one_or_none()
        if exists is None:
            conn.execute(sa.insert(t.day).values(date=day, planned_type=planned_type))
        else:
            conn.execute(
                sa.update(t.day).where(t.day.c.date == day).values(planned_type=planned_type)
            )
    columns: list[dict[str, Any]]
    if lines is None:
        if planned_type is None:  # unreachable: checked above; keeps the type narrow
            raise DomainError("invalid_argument", "give items or a planned_type")
        template = [r for r in _template_lines(conn, planned_type) if meal in (None, r.meal)]
        if not template:
            raise DomainError(
                "invalid_argument", f"no template for {planned_type}; save_plan_template first"
            )
        columns = [
            {
                "meal": r.meal,
                "planned_time": r.planned_time,
                "product_id": None
                if r.product_id is None
                else current_product(conn, r.product_id).id,
                "quantity": r.quantity,
                "unit": r.unit,
                "placeholder_text": r.placeholder_text,
                "note": r.note,
            }
            for r in template
        ]
    else:
        if meal is not None and any(line.meal != meal for line in lines):
            raise DomainError("invalid_argument", f"with meal={meal}, every item must be {meal}")
        columns = [_check_line(conn, line) for line in lines]
    for line in pending_lines(conn, day, meal):
        conn.execute(
            sa.update(t.plan_item).where(t.plan_item.c.id == line.id).values(removed_at=now)
        )
    for c in columns:
        conn.execute(sa.insert(t.plan_item).values(day=day, **c))
    projected = projected_state(conn, day, None, [])
    return models.PlanResult(
        plan=day_view(conn, day).plan, projected=projected, warnings=_plan_warnings(projected)
    )


# propose_plan ---------------------------------------------------------------------------------


def _alternative_items(
    conn: sa.Connection, alt: models.Alternative
) -> list[tuple[int | None, Item, str | None]]:
    """(product id as given, domain item, unit) per item; free items carry no product."""
    out: list[tuple[int | None, Item, str | None]] = []
    for item in alt.items:
        q = item.quantity
        if isinstance(item, models.FreeItemIn):
            nutrients = item.nutrients.model_dump()
            free = FreeItem(Quantity(q.value, q.unit, q.state), item.provenance, nutrients)
            out.append((None, free, None))
            continue
        product = current_product(conn, item.product_id)
        domain = ProductItem(to_product(product), Quantity(q.value, q.unit, q.state), "weighed")
        convert(domain.product.conversions, domain.quantity)
        out.append((item.product_id, domain, q.unit))
    return out


def _goal(conn: sa.Connection, day: date, meal: str | None, goal: models.Solve) -> dict[str, float]:
    if isinstance(goal.goal, dict):
        if not goal.goal:
            raise DomainError("invalid_argument", "an explicit goal names at least one nutrient")
        return goal.goal
    if meal is None:
        raise DomainError("invalid_argument", "a goal from the plan needs the meal")
    lines = [line for line in pending_lines(conn, day, meal) if line.product_id is not None]
    if not lines:
        raise DomainError(
            "invalid_argument", f"nothing is planned for {meal}; give the goal as nutrients"
        )
    totals = day_total([_line_item(conn, line) for line in lines], None).totals
    names = ["kcal"] if goal.goal == "energy" else ["kcal", "protein_g"]
    out = {}
    for n in names:
        value = totals[n].value
        if value is None:
            raise DomainError("invalid_argument", f"the planned {meal} has no known {n}")
        out[n] = value
    return out


def _solve(
    items: list[tuple[int | None, Item, str | None]],
    solve: models.Solve,
    goal: dict[str, float],
) -> tuple[list[tuple[int | None, Item, str | None]], models.Solution | None]:
    targets = [i for i, (pid, _, _) in enumerate(items) if pid in solve.items]
    if not targets:
        return items, None
    solve_items = []
    for i in targets:
        pid, item, unit = items[i]
        if not isinstance(item, ProductItem) or unit not in SOLVABLE_UNITS:
            raise DomainError(
                "invalid_argument", f"product {pid} can be solved in g, ml or piece only"
            )
        bound = solve.bounds.get(pid) if pid is not None else None
        solve_items.append(
            SolveItem(
                item.product,
                item.quantity.value,
                unit,
                bound.min if bound else None,
                bound.max if bound else None,
            )
        )
    fixed = [item for i, (_, item, _) in enumerate(items) if i not in targets]
    result = solve_meal(fixed, solve_items, goal)
    if result.items is None:
        return items, models.Solution(items=None, residual={}, no_solution=result.no_solution)
    rounded: dict[int, float] = {}
    out_items = []
    for i, r in zip(targets, result.items, strict=True):
        pid, _, unit = items[i]
        if pid is None or unit is None:
            raise DomainError("invalid_argument", "only catalog products can be solved")
        rounded[i] = r.rounded
        out_items.append(
            models.SolvedItem(product_id=pid, unit=unit, exact=r.exact, rounded=r.rounded)
        )
    solved = []
    for i, (pid, item, unit) in enumerate(items):
        if i in rounded:
            if rounded[i] <= 0:
                continue  # solved away: the meal goes without it
            if isinstance(item, ProductItem):
                new_q = dataclasses.replace(item.quantity, value=rounded[i])
                item = dataclasses.replace(item, quantity=new_q)
        solved.append((pid, item, unit))
    return solved, models.Solution(items=out_items, residual=result.residual, no_solution=None)


def _stock_short(
    conn: sa.Connection,
    day: date,
    without_meal: str | None,
    items: list[tuple[int | None, Item, str | None]],
) -> list[models.StockShort]:
    needed: dict[int, float] = {}
    for line in pending_lines(conn, day):
        if line.product_id is None or line.meal == without_meal:
            continue
        product = resolve_product(conn, line.product_id)
        c = convert(to_product(product).conversions, amount(line))
        needed[product.id] = needed.get(product.id, 0.0) + c.stock_quantity
    for pid, item, _ in items:
        if pid is None or not isinstance(item, ProductItem):
            continue
        product_id = current_product(conn, pid).id
        c = convert(item.product.conversions, item.quantity)
        needed[product_id] = needed.get(product_id, 0.0) + c.stock_quantity
    out = []
    for product_id, need in sorted(needed.items()):
        on_hand = stock(conn, product_id)
        short = need - max(on_hand, 0.0)
        if short > 0:
            out.append(
                models.StockShort(product_id=product_id, needed=need, on_hand=on_hand, short=short)
            )
    return out


def propose_plan(
    conn: sa.Connection,
    day: date,
    meal: str | None,
    alternatives: list[models.Alternative],
    solve: models.Solve | None,
) -> models.ProposePlanResult:
    goal = _goal(conn, day, meal, solve) if solve is not None else None
    results = []
    for alt in alternatives:
        items = _alternative_items(conn, alt)
        solution = None
        if solve is not None and goal is not None:
            items, solution = _solve(items, solve, goal)
        domain_items = [item for _, item, _ in items]
        meal_totals = day_total(domain_items, None).totals
        prices = [i.price for i in alt.items if isinstance(i, models.FreeItemIn)]
        all_priced = len(prices) == len(alt.items) and all(p is not None for p in prices)
        results.append(
            models.AlternativeResult(
                label=alt.label,
                meal_totals={n: meal_totals[n].value for n in CORE_NUTRIENTS},
                projected=projected_state(conn, day, meal, domain_items),
                stock_short=_stock_short(conn, day, meal, items),
                price=sum(p for p in prices if p is not None) if all_priced else None,
                price_vs_cheapest=None,
                solution=solution,
            )
        )
    priced = [r.price for r in results if r.price is not None]
    if priced:
        cheapest = min(priced)
        for r in results:
            if r.price is not None:
                r.price_vs_cheapest = r.price - cheapest
    return models.ProposePlanResult(alternatives=results)


# Weighed ahead --------------------------------------------------------------------------------


def prepare_planned(
    conn: sa.Connection,
    day: date,
    meal: str,
    weighed: dict[int, tuple[float, float | None] | None],
    now: datetime,
) -> None:
    """Keep what the scale said for a meal eaten later (R9.17): nothing is logged and no stock
    moves. Each line gives its amount and, when it is pieces that were weighed, their grams. None
    means the line will not be eaten and leaves the plan."""
    lines = [line for line in pending_lines(conn, day, meal) if line.product_id is not None]
    if not lines or {line.id for line in lines} != set(weighed):
        raise DomainError("plan_changed", f"the plan of {meal} on {day} is not the one shown")
    p = t.plan_item
    for line in lines:
        value = weighed[line.id]
        if value is None:
            change: dict[str, Any] = {"removed_at": now}
        else:
            quantity, grams = value
            if grams is not None:  # refuses a product not counted in pieces, and a slipped digit
                conversions = to_product(resolve_product(conn, line.product_id)).conversions
                convert_measured_pieces(conversions, Quantity(grams, "g", None), quantity)
            change = {"prepared_quantity": quantity, "prepared_g": grams, "prepared_at": now}
        conn.execute(sa.update(p).where(p.c.id == line.id).values(**change))


def wait_again(conn: sa.Connection, entry_id: int, now: datetime) -> None:
    """The entry just removed was a planned meal not eaten yet (R9.17): its line, which removing
    the entry took out of the plan, comes back with the weight it already had."""
    e = conn.execute(sa.select(t.intake_entry).where(t.intake_entry.c.id == entry_id)).one()
    if e.plan_item_id is None:
        raise DomainError("invalid_argument", f"entry {entry_id} was not planned")
    p = t.plan_item
    line = conn.execute(sa.select(p).where(p.c.id == e.plan_item_id)).one()
    prepared: dict[str, Any] = {}
    if e.provenance == "weighed" and e.unit == line.unit:
        prepared = {"prepared_quantity": e.quantity, "prepared_g": None, "prepared_at": now}
    elif e.provenance == "weighed" and line.unit == "piece" and e.pieces is not None:
        prepared = {"prepared_quantity": e.pieces, "prepared_g": e.quantity, "prepared_at": now}
    conn.execute(sa.update(p).where(p.c.id == line.id).values(removed_at=None, **prepared))


def adjust_planned(
    conn: sa.Connection, day: date, amounts: dict[int, float], now: datetime
) -> None:
    """Change what is planned in lines nobody has weighed yet (R9.20). The first plan is kept, and
    going back to it leaves the line as if it had never changed."""
    lines = {line.id: line for line in pending_lines(conn, day) if line.product_id is not None}
    p = t.plan_item
    for line_id, value in amounts.items():
        line = lines.get(line_id)
        if line is None or line.prepared_quantity is not None:
            raise DomainError("plan_changed", f"the plan of {day} is not the one shown")
        back = value == line.quantity
        conn.execute(
            sa.update(p)
            .where(p.c.id == line_id)
            .values(adjusted_quantity=None if back else value, adjusted_at=None if back else now)
        )


def change_meal(
    conn: sa.Connection,
    day: date,
    meal: str,
    removed: list[int],
    amounts: dict[int, float],
    added: list[tuple[int, models.QuantityIn]],
    now: datetime,
    out_text: str | None = None,
) -> None:
    """Edit a planned meal by hand (R9.38). Lines keep their ids, so what the phone wrote about
    them later still finds them; a weighed line can go but its amount is what the scale said."""
    lines = {line.id: line for line in pending_lines(conn, day, meal)}
    if not {*removed, *amounts} <= set(lines):
        raise DomainError("plan_changed", f"the plan of {meal} on {day} is not the one shown")
    if set(removed) & set(amounts):
        raise DomainError("invalid_argument", "a line is changed or removed, not both")
    p = t.plan_item
    if amounts:
        adjust_planned(conn, day, amounts, now)
    for line_id in removed:
        conn.execute(sa.update(p).where(p.c.id == line_id).values(removed_at=now))
    time = usual_time(conn, day, meal)
    for product_id, quantity in added:
        line = models.PlannedProduct(
            meal=cast(models.Meal, meal),
            product_id=product_id,
            quantity=quantity,
            planned_time=time,
        )
        conn.execute(sa.insert(p).values(day=day, **_check_line(conn, line)))
    if out_text is not None:
        # What was planned at home goes, all of it: the phone may not have shown every line.
        if added or amounts:
            raise DomainError("invalid_argument", "a meal eaten out has no lines")
        for line_id in set(lines) - set(removed):
            conn.execute(sa.update(p).where(p.c.id == line_id).values(removed_at=now))
        out = models.Placeholder(meal=cast(models.Meal, meal), text=out_text, planned_time=time)
        conn.execute(sa.insert(p).values(day=day, **_check_line(conn, out)))


def usual_time(conn: sa.Connection, day: date, meal: str) -> Any:
    """The hour of the meal's other lines that day, or else of the last time it was planned."""
    p = t.plan_item
    return conn.execute(
        sa.select(p.c.planned_time)
        .where(p.c.meal == meal, p.c.day <= day, p.c.planned_time.is_not(None))
        .order_by(p.c.day.desc(), p.c.id.desc())
        .limit(1)
    ).scalar_one_or_none()


# confirm_planned ------------------------------------------------------------------------------


def confirm_planned(
    conn: sa.Connection,
    day: date,
    meal: str,
    adjustments: list[models.Adjustment],
    policy: Policy,
    now: datetime,
) -> models.LogResult:
    lines = [line for line in pending_lines(conn, day, meal) if line.product_id is not None]
    if not lines:
        raise DomainError("invalid_argument", f"nothing is pending for {meal} on {day}")
    by_line: dict[int, models.Adjustment] = {}
    for adj in adjustments:
        if adj.plan_item_id is not None:
            matches = [line for line in lines if line.id == adj.plan_item_id]
        elif adj.product_id is not None:
            matches = [
                line
                for line in lines
                if adj.product_id in (line.product_id, current_product(conn, line.product_id).id)
            ]
        else:
            raise DomainError("invalid_argument", "an adjustment names plan_item_id or product_id")
        if not matches:
            raise DomainError("not_found", f"no pending {meal} line matches {adj.model_dump()}")
        if len(matches) > 1:
            raise DomainError(
                "invalid_argument", "that product is planned twice in this meal; use plan_item_id"
            )
        if adj.removed == (adj.quantity is not None):
            raise DomainError("invalid_argument", "an adjustment gives a quantity or removed: true")
        if adj.pieces is not None and adj.quantity is None:
            raise DomainError(
                "invalid_argument", "pieces go with the measured weight in quantity, in g"
            )
        by_line[matches[0].id] = adj

    prepared: list[tuple[int, Prepared]] = []
    removed: list[int] = []
    for line in lines:
        chosen = by_line.get(line.id)
        if chosen is not None and chosen.removed:
            removed.append(line.id)
            continue
        if chosen is not None and chosen.quantity is not None:
            item = models.ProductItemIn(
                product_id=line.product_id,
                quantity=chosen.quantity,
                pieces=chosen.pieces,
                provenance="weighed",
            )
        elif line.unit in FIXED_PORTION_UNITS or line.prepared_quantity is not None:
            fixed = line.unit in FIXED_PORTION_UNITS and line.prepared_g is None
            eaten = measured(line)
            item = models.ProductItemIn(
                product_id=line.product_id,
                quantity=models.QuantityIn(
                    value=eaten.value, unit="g" if line.prepared_g is not None else line.unit
                ),
                pieces=None if line.prepared_g is None else line.prepared_quantity,
                provenance="label_portion" if fixed else "weighed",
            )
        else:
            product = resolve_product(conn, line.product_id)
            raise DomainError(
                "quantity_required",
                f"{product.name} is planned in {line.unit}: weigh it or send a photo (R2.10)",
            )
        p = prepare(conn, item, policy, False, len(prepared))
        prepared.append(
            (line.id, dataclasses.replace(p, entry=p.entry | {"plan_item_id": line.id}))
        )

    written = [write_prepared(conn, p, day, meal, now) for _, p in prepared]
    for line_id in removed:
        conn.execute(
            sa.update(t.plan_item).where(t.plan_item.c.id == line_id).values(removed_at=now)
        )
    view = day_view(conn, day)
    products = {p.product_id for _, p in prepared if p.product_id is not None}
    return models.LogResult(
        state=day_state(view),
        entries=[e for e in view.entries if e.id in set(written)],
        warnings=write_warnings(conn, view, products),
    )
