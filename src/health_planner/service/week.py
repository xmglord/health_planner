"""The week of meals (ADR 0011; requirements R9.42-R9.45): what the rules of `domain/week.py` need
from the database, and an accepted week into the plan. Proposing writes nothing.
"""

from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import Any

import sqlalchemy as sa
from pydantic import BaseModel, ConfigDict, Field

from health_planner.api import models
from health_planner.db import schema as t
from health_planner.domain import stock as stock_rules
from health_planner.domain import week as rules
from health_planner.domain.errors import DomainError
from health_planner.domain.solver import per_unit
from health_planner.domain.units import Quantity
from health_planner.service import inventory, plan
from health_planner.service.day_view import (
    day_view,
    planned_quantity,
    resolve_product,
    target_for,
    to_product,
)

PAST_DAYS = 90
ALWAYS = 0.6  # planned so this often in the same amount, it is a portion and does not move
MAX_DAYS = 7
MEALS: tuple[models.Meal, ...] = ("breakfast", "lunch", "snack", "dinner")
HABIT_DAYS = 5  # eaten on so many days, something bought now and then is bought for a plan


class WeekDay(BaseModel):
    model_config = ConfigDict(extra="forbid")

    day: date
    type: models.DayTypeName
    out: list[models.Meal] = Field(default=[], description="Meals eaten out")


class Wanted(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_ids: list[int] = Field(min_length=1, description="Any of these")
    times: int = Field(default=1, ge=1, le=MAX_DAYS)
    days: list[date] = Field(default=[], description="Only on these; empty is any")


class ProposeWeek(BaseModel):
    model_config = ConfigDict(extra="forbid")

    days: list[WeekDay] = Field(min_length=1, max_length=MAX_DAYS)
    wants: list[Wanted] = Field(default=[], max_length=20)
    avoid: list[int] = Field(default=[], max_length=50, description="Products to leave out")


class WeekLine(BaseModel):
    product_id: int
    name: str
    quantity: float
    unit: models.Unit
    kcal: float
    protein_g: float


class WeekMeal(BaseModel):
    lines: list[WeekLine]
    kcal: float
    protein_g: float


class MealSlot(BaseModel):
    meal: models.Meal
    out: bool
    chosen: WeekMeal | None = Field(description="Null when eaten out, or when nothing past fits")
    options: list[WeekMeal] = Field(description="Others that fit with the rest of the day")


class ProposedDay(BaseModel):
    day: date
    type: models.DayTypeName
    target: models.Target
    free_kcal: float = Field(description="Left for what is eaten out")
    meals: list[MealSlot]


class ProposedWeek(BaseModel):
    days: list[ProposedDay]


def line_of(
    product: sa.Row[Any], quantity: float, unit: str, low: float, high: float
) -> rules.Line | None:
    """Null when its energy or protein is unknown: a meal without figures cannot meet a target."""
    p = to_product(product)
    values = per_unit(p, unit)
    kcal, protein = values["kcal"], values["protein_g"]
    if kcal is None or protein is None:
        return None
    each = stock_rules.as_stock(p.conversions, Quantity(1.0, unit, None))
    return rules.Line(product.id, unit, quantity, low, high, kcal, protein, each)


def on_hand(conn: sa.Connection) -> dict[int, float]:
    return {x.product_id: x.stock for x in inventory.get_inventory(conn, None).products}


def accepted_meals(
    conn: sa.Connection, today: date
) -> tuple[dict[str, list[rules.Combination]], dict[int, sa.Row[Any]]]:
    """The meals eaten as planned. A plan not eaten yet proves nothing: counting it, a proposal
    became the reason for the next one."""
    p, e = t.plan_item, t.intake_entry
    eaten = sa.select(e.c.plan_item_id).where(
        e.c.plan_item_id.is_not(None), e.c.superseded_by.is_(None), e.c.removed_at.is_(None)
    )
    rows = conn.execute(
        sa.select(p)
        .where(
            p.c.day >= today - timedelta(PAST_DAYS),
            p.c.product_id.is_not(None),
            p.c.superseded_by.is_(None),
            p.c.removed_at.is_(None),
            p.c.id.in_(eaten),
        )
        .order_by(p.c.day, p.c.id)
    ).all()
    products: dict[int, sa.Row[Any]] = {}
    meals: dict[tuple[date, str], list[rules.Line]] = defaultdict(list)
    unknown = set()
    for row in rows:
        product = resolve_product(conn, row.product_id)
        products[product.id] = product
        if product.retired_at is not None:
            unknown.add((row.day, row.meal))
            continue
        quantity = planned_quantity(row) or 0.0
        line = line_of(product, quantity, row.unit, quantity, quantity)
        if line is None or line.quantity <= 0:
            unknown.add((row.day, row.meal))
        else:
            meals[row.day, row.meal].append(line)
    amounts: dict[tuple[str, int, str], list[float]] = defaultdict(list)
    for (_, meal), lines in meals.items():
        for x in lines:
            amounts[meal, x.product_id, x.unit].append(x.quantity)
    out: dict[str, dict[frozenset[int], rules.Combination]] = {m: {} for m in MEALS}
    for (day, meal), lines in meals.items():
        ids = frozenset(x.product_id for x in lines)
        if (day, meal) in unknown or len(ids) != len(lines):
            continue
        before = out[meal].get(ids)
        wide = []
        for x in lines:
            planned = amounts[meal, x.product_id, x.unit]
            usual, times = Counter(planned).most_common(1)[0]
            if times > 1 and times >= ALWAYS * len(planned):
                wide.append(replace(x, quantity=usual, low=usual, high=usual))
            else:
                wide.append(replace(x, low=min(planned), high=max(planned)))
        out[meal][ids] = rules.Combination(tuple(wide), before.times + 1 if before else 1)
    return {m: list(c.values()) for m, c in out.items()}, products


def bought(
    conn: sa.Connection, products: Iterable[sa.Row[Any]], today: date, wanted: Collection[int] = ()
) -> frozenset[int]:
    """What a plan may put on the shopping list: what is always bought, what became a habit, and
    what the user asks for. Anything else is used only while there is some."""
    e = t.intake_entry
    days = {
        r.product_id: r.days
        for r in conn.execute(
            sa.select(e.c.product_id, sa.func.count(e.c.day.distinct()).label("days"))
            .where(
                e.c.day >= today - timedelta(PAST_DAYS),
                e.c.product_id.is_not(None),
                e.c.superseded_by.is_(None),
                e.c.removed_at.is_(None),
            )
            .group_by(e.c.product_id)
        )
    }
    return frozenset(
        p.id
        for p in products
        if p.category == "staple"
        or p.id in wanted
        or (p.category == "occasional" and days.get(p.id, 0) >= HABIT_DAYS)
    )


def _pantry(
    conn: sa.Connection,
    products: Mapping[int, sa.Row[Any]],
    today: date,
    replanned: set[date],
    wanted: Collection[int] = (),
) -> rules.Pantry:
    """What there will be for the days replanned: the others keep what they need."""
    stock = on_hand(conn)
    last = max(replanned)
    day = today
    while day <= last:
        for line in plan.pending_lines(conn, day) if day not in replanned else []:
            if line.product_id is None:
                continue
            product = resolve_product(conn, line.product_id)
            need = stock_rules.as_stock(to_product(product).conversions, plan.amount(line))
            stock[product.id] = stock.get(product.id, 0.0) - need
        day += timedelta(1)
    return rules.Pantry(
        stock,
        {pid: p.package_quantity for pid, p in products.items()},
        bought(conn, products.values(), today, wanted),
    )


def _meals(day: WeekDay) -> list[models.Meal]:
    """A snack only on training days, as the user asked."""
    return [m for m in MEALS if m != "snack" or day.type != "rest"]


def propose_week(conn: sa.Connection, request: ProposeWeek, today: date) -> ProposedWeek:
    days = sorted(request.days, key=lambda d: d.day)
    if len({d.day for d in days}) != len(days):
        raise DomainError("invalid_argument", "a day is given twice")
    if days[0].day <= today or days[-1].day > today + timedelta(MAX_DAYS):
        raise DomainError("invalid_argument", "a week is planned from tomorrow, seven days ahead")
    past, products = accepted_meals(conn, today)
    goals, targets = [], []
    for d in days:
        target = target_for(conn, d.day, d.type)
        if target is None or not target.kcal or not target.protein_g:
            raise DomainError("not_found", f"there is no target for {d.type}")
        targets.append(target)
        meals = _meals(d)
        goals.append(
            rules.DayGoal(
                target.kcal,
                target.protein_g,
                target.protein_g_max or float("inf"),
                tuple(m for m in meals if m not in d.out),
                tuple(m for m in meals if m in d.out),
            )
        )
    week = rules.plan_week(
        goals,
        past,
        _pantry(
            conn,
            products,
            today,
            {d.day for d in days},
            {pid for x in request.wants for pid in x.product_ids},
        ),
        [
            rules.Want(
                frozenset(x.product_ids),
                max(x.times, len(on)),
                on,
            )
            for x in request.wants
            for on in [frozenset(i for i, d in enumerate(days) if d.day in x.days)]
        ],
        frozenset(request.avoid),
    )
    return ProposedWeek(
        days=[
            ProposedDay(
                day=d.day,
                type=d.type,
                target=target,
                free_kcal=planned.free_kcal,
                meals=[
                    MealSlot(
                        meal=m,
                        out=m in d.out,
                        chosen=shown(planned.meals[m], products) if m in planned.meals else None,
                        options=[shown(c, products) for c in planned.options.get(m, [])],
                    )
                    for m in _meals(d)
                ],
            )
            for d, target, planned in zip(days, targets, week, strict=True)
        ]
    )


# The rest of a day -----------------------------------------------------------------------------


class FillDay(BaseModel):
    model_config = ConfigDict(extra="forbid")

    day: date


class FilledMeal(BaseModel):
    meal: models.Meal
    changed: bool
    lines: list[WeekLine]


class DayWay(BaseModel):
    kcal: float = Field(description="What the day would end at")
    protein_g: float
    meals: list[FilledMeal] = Field(description="The meals still to be weighed")


class FilledDay(BaseModel):
    ways: list[DayWay] = Field(description="Empty when nothing gets nearer the target")


def _still_ahead(meal: str, training: bool) -> bool:
    """An empty breakfast is one skipped; an empty dinner is still to come."""
    return meal == "dinner" or (meal == "snack" and training)


def fill_day(conn: sa.Connection, day: date, today: date) -> FilledDay:
    """How the meals nobody has weighed could make up for what the day lacks (R9.47)."""
    if not today <= day <= today + timedelta(MAX_DAYS):
        raise DomainError("invalid_argument", "only today or a day ahead can be filled")
    view = day_view(conn, day)
    target = view.target
    if target is None or not target.kcal or not target.protein_g:
        raise DomainError("not_found", "the day has no target")
    past, products = accepted_meals(conn, today)
    usual = {(m, x.product_id, x.unit): x for m, cs in past.items() for c in cs for x in c.lines}
    kcal, protein = view.totals["kcal"].value or 0.0, view.totals["protein_g"].value or 0.0
    already = {e.product_id for e in view.entries if e.product_id is not None}
    now: dict[models.Meal, rules.Combination] = {}
    out: list[str] = []
    pending = plan.pending_lines(conn, day)
    for meal in MEALS:
        rows = [r for r in pending if r.meal == meal]
        if any(r.product_id is None for r in rows):
            out.append(meal)
            continue
        weighed = any(r.prepared_quantity is not None for r in rows)
        lines = []
        for r in rows:
            product = resolve_product(conn, r.product_id)
            products[product.id] = product
            q = plan.measured(r)
            line = line_of(product, q.value, q.unit, q.value, q.value)
            if line is None:
                raise DomainError("invalid_argument", f"{product.name} has no known energy")
            known = usual.get((meal, product.id, line.unit))
            if known is not None and not weighed:
                line = replace(line, low=min(known.low, q.value), high=max(known.high, q.value))
            lines.append(line)
        if weighed:
            kcal += sum(x.energy() for x in lines)
            protein += sum(x.protein_g * x.quantity for x in lines)
            already |= {x.product_id for x in lines}
            continue
        eaten = any(e.meal == meal for e in view.entries)
        if lines or (not eaten and _still_ahead(meal, view.day_type.effective != "rest")):
            now[meal] = rules.Combination(tuple(lines))
    if not now:
        return FilledDay(ways=[])
    goal = rules.DayGoal(
        target.kcal,
        target.protein_g,
        target.protein_g_max or float("inf"),
        tuple(now),
        tuple(out),
        kcal,
        protein,
    )
    pantry = _pantry(conn, products, today, {day})
    if day == today:  # nobody goes shopping for tonight
        pantry = replace(pantry, buyable=frozenset())
    ways = rules.fill_day(
        goal, {str(m): c for m, c in now.items()}, past, pantry, frozenset(already)
    )
    return FilledDay(
        ways=[
            DayWay(
                kcal=kcal + sum(c.kcal for c in way.values()),
                protein_g=protein + sum(c.protein_g for c in way.values()),
                meals=[
                    FilledMeal(
                        meal=m, changed=way[m] != now[m], lines=shown(way[m], products).lines
                    )
                    for m in now
                ],
            )
            for way in ways
        ]
    )


def shown(c: rules.Combination, products: Mapping[int, sa.Row[Any]]) -> WeekMeal:
    return WeekMeal(
        lines=[
            WeekLine(
                product_id=x.product_id,
                name=products[x.product_id].name,
                quantity=x.quantity,
                unit=x.unit,  # type: ignore[arg-type]
                kcal=x.energy(),
                protein_g=x.protein_g * x.quantity,
            )
            for x in c.lines
        ],
        kcal=c.kcal,
        protein_g=c.protein_g,
    )


# An accepted week -----------------------------------------------------------------------------


class SavedLine(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: int
    quantity: models.QuantityIn


class SavedMeal(BaseModel):
    """Lines, or eaten out, or neither: then nothing is planned for it."""

    model_config = ConfigDict(extra="forbid")

    meal: models.Meal
    out: bool = False
    lines: list[SavedLine] = []


class SavedDay(BaseModel):
    model_config = ConfigDict(extra="forbid")

    day: date
    type: models.DayTypeName
    meals: list[SavedMeal]


def save_week(
    conn: sa.Connection, days: Sequence[SavedDay], out_text: str, today: date, now: datetime
) -> None:
    """In place of what was still pending on those days. The figures are not taken from the phone:
    a line is a product and an amount, checked like any other plan."""
    for d in days:
        if not today < d.day <= today + timedelta(MAX_DAYS):
            raise DomainError(
                "invalid_argument", "a week is planned from tomorrow, seven days ahead"
            )
        lines: list[models.PlanLineIn] = []
        for m in d.meals:
            if m.out and m.lines:
                raise DomainError("invalid_argument", "a meal eaten out has no lines")
            time = plan.usual_time(conn, d.day, m.meal)
            if m.out:
                lines.append(models.Placeholder(meal=m.meal, text=out_text, planned_time=time))
            lines += [
                models.PlannedProduct(
                    meal=m.meal, product_id=x.product_id, quantity=x.quantity, planned_time=time
                )
                for x in m.lines
            ]
        plan.save_plan(conn, d.day, lines, None, d.type, now)
