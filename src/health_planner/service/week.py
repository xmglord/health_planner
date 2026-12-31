"""The week of meals (ADR 0011; requirements R9.42-R9.45): what the rules of `domain/week.py` need
from the database, and an accepted week into the plan. Proposing writes nothing.
"""

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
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
from health_planner.service import diet_rules, inventory, plan
from health_planner.service.day_view import (
    day_view,
    planned_quantity,
    resolve_product,
    target_for,
    to_product,
)
from health_planner.service.intake import current_product

PAST_DAYS = 90
ALWAYS = 0.6  # planned so this often in the same amount, it is a portion and does not move
MAX_DAYS = 7
MEALS: tuple[models.Meal, ...] = ("breakfast", "lunch", "snack", "dinner")
BUYABLE = ("staple", "occasional")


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
    """The meals eaten as planned, and those planned from today on: what the user accepted."""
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
            sa.or_(p.c.day >= today, p.c.id.in_(eaten)),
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


@dataclass(frozen=True)
class UserRules:
    """What the user decided, as the planner reads it."""

    kept: rules.Rules
    wants: list[rules.Want]
    always: frozenset[int]
    home: frozenset[int]

    def buys(self, product: sa.Row[Any]) -> bool:
        """The user's word on a food, or else what its category says."""
        if product.id in self.home:
            return False
        return product.id in self.always or product.category in BUYABLE


def user_rules(
    conn: sa.Connection,
    today: date,
    planned: Sequence[date],
    products: dict[int, sa.Row[Any]],
    past: Mapping[str, Sequence[rules.Combination]],
) -> UserRules:
    """The rules switched on. Foods that may take the place of another join `products`."""
    names = diet_rules.known(conn)
    needs, apart = [], []
    most: list[rules.Want] = []
    wants: list[rules.Want] = []
    uses: dict[str, frozenset[int]] = dict.fromkeys(diet_rules.USES, frozenset())
    groups: list[frozenset[int]] = []
    for x in diet_rules.rules_now(conn):
        if not x.enabled:
            continue
        these, those = names.all(x.product_ids), names.all(x.with_ids)
        match x.kind:
            case "needs":
                needs.append((these, those))
            case "apart":
                apart.append((these, those))
            case "same":
                groups.append(frozenset(x.product_ids))
            case "always" | "home" | "unused":
                uses[x.kind] |= these
            case "at_least" | "at_most":
                met = diet_rules.times_met(conn, these, today, max(planned), planned)
                left = rules.Want(these, max(x.times - met, 0))
                (most if x.kind == "at_most" else wants).append(left)
            case "eat_out":
                pass  # the phone marks those days, where they can be changed
    alike = _alike(conn, groups, names, products, past)
    found = rules.Rules(tuple(needs), tuple(apart), uses["unused"], tuple(most), alike)
    return UserRules(found, wants, uses["always"], uses["home"])


def _alike(
    conn: sa.Connection,
    groups: Sequence[frozenset[int]],
    names: diet_rules.Known,
    products: dict[int, sa.Row[Any]],
    past: Mapping[str, Sequence[rules.Combination]],
) -> dict[tuple[int, str], tuple[rules.Line, ...]]:
    planned = {(x.product_id, x.unit) for cs in past.values() for c in cs for x in c.lines}
    out: dict[tuple[int, str], tuple[rules.Line, ...]] = {}
    for pid, unit in planned:
        now = names.latest.get(pid, pid)
        ones = []
        for other in sorted(frozenset[int]().union(*(g for g in groups if now in g)) - {now}):
            product = resolve_product(conn, other)
            line = _one(product, unit) if product.retired_at is None else None
            if line is not None:
                products[product.id] = product
                ones.append(line)
        if ones:
            out[pid, unit] = tuple(ones)
    return out


def _one(product: sa.Row[Any], unit: str) -> rules.Line | None:
    """One unit of it: the unit of the food it stands in for or, when it has no such, its own."""
    for u in dict.fromkeys((unit, product.unit)):
        try:
            return line_of(product, 1.0, u, 1.0, 1.0)
        except DomainError:
            continue
    return None


def _pantry(
    conn: sa.Connection,
    products: Mapping[int, sa.Row[Any]],
    today: date,
    replanned: set[date],
    mine: UserRules,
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
        frozenset(pid for pid, p in products.items() if mine.buys(p)),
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
    mine = user_rules(conn, today, [d.day for d in days], products, past)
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
        _pantry(conn, products, today, {d.day for d in days}, mine),
        [
            rules.Want(
                frozenset(x.product_ids),
                max(x.times, len(on)),
                on,
            )
            for x in request.wants
            for on in [frozenset(i for i, d in enumerate(days) if d.day in x.days)]
        ]
        + mine.wants,
        frozenset(request.avoid),
        mine.kept,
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
    mine = user_rules(conn, today, [day], products, past)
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
    pantry = _pantry(conn, products, today, {day}, mine)
    if day == today:  # nobody goes shopping for tonight
        pantry = replace(pantry, buyable=frozenset())
    ways = rules.fill_day(
        goal,
        {str(m): c for m, c in now.items()},
        past,
        pantry,
        frozenset(already),
        rules=mine.kept,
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


# One meal --------------------------------------------------------------------------------------


class MealOptions(BaseModel):
    """What else one meal could be: what was eaten before, or the foods the user put together."""

    model_config = ConfigDict(extra="forbid")

    day: date
    meal: models.Meal
    kcal: float = Field(gt=0, le=3000, description="What the meal has room for")
    others: list[int] = Field(default=[], description="Products in the rest of the day")
    product_ids: list[int] = Field(
        default=[], max_length=8, description="The user's own meal: only its amounts are missing"
    )


class Options(BaseModel):
    options: list[WeekMeal]


# For a food with no portion on record: what a person puts on a plate. The user sees it and can
# change it; one with a past keeps to that past.
NEW_G = (30.0, 100.0, 250.0)
NEW_SHARE = (0.5, 1.5)  # of a portion that was always the same


def portion(
    product: sa.Row[Any], meal: str, past: Mapping[str, Sequence[rules.Combination]]
) -> rules.Line | None:
    """As it was planned before, in this meal or another; a plate's worth when it never was."""
    for name in (meal, *(m for m in past if m != meal)):
        for c in past[name]:
            for line in c.lines:
                if line.product_id == product.id:
                    if line.moves or line.unit not in ("g", "ml"):
                        return line
                    # Always the same amount in the plan; in a new meal it has to give some.
                    q = line.quantity
                    return replace(line, low=NEW_SHARE[0] * q, high=NEW_SHARE[1] * q)
    if product.unit == "piece":
        return line_of(product, 1.0, "piece", 1.0, 1.0)
    low, usual, high = NEW_G
    return line_of(product, usual, product.unit, low, high)


def meal_options(conn: sa.Connection, request: MealOptions, today: date) -> Options:
    past, products = accepted_meals(conn, today)
    if request.product_ids:
        lines = []
        for pid in dict.fromkeys(request.product_ids):
            product = current_product(conn, pid)
            products[product.id] = product
            line = portion(product, request.meal, past)
            if line is None:
                raise DomainError("invalid_argument", f"{product.name} has no known energy")
            lines.append(line)
        made = rules.fit({"it": rules.Combination(tuple(lines), 0)}, request.kcal)["it"]
        return Options(options=[shown(made, products)])
    mine = user_rules(conn, today, [request.day], products, past)
    found = rules.meal_options(
        request.meal,
        request.kcal,
        past,
        _pantry(conn, products, today, {request.day}, mine),
        mine.kept,
        frozenset(request.others),
    )
    return Options(options=[shown(c, products) for c in found])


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
