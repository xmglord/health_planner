"""The meal solver of propose_plan (requirements §2.3, R1.2, R2.8, R3.2).

The specification is `solve_meal` in test_vectors/reference.py; this implementation passes the
`solver` suite. Quantities to solve meet the goal (meal totals per nutrient) with the least
change to the plan, each item weighted by its planned energy, so energy alone scales the meal by
one factor. A quantity outside its range goes to the bound it crossed and the rest are solved
again. Rounding is half up to whole grams, millilitres or pieces.
"""

import math
from dataclasses import dataclass

from health_planner.domain.totals import Item, Product, ProductItem, item_values
from health_planner.domain.units import Quantity, round_half_up

SOLVE_STEP = {"g": 1.0, "ml": 1.0, "piece": 1.0}


@dataclass(frozen=True)
class SolveItem:
    product: Product
    quantity: float  # the planned quantity, in `unit`
    unit: str  # g, ml or piece
    min: float | None = None
    max: float | None = None


@dataclass(frozen=True)
class Solved:
    exact: float
    rounded: float


@dataclass(frozen=True)
class Solution:
    items: list[Solved] | None  # in the order given; None when there is no solution
    residual: dict[str, float]  # goal minus the rounded meal, per goal nutrient
    no_solution: str | None = None


def per_unit(product: Product, unit: str) -> dict[str, float | None]:
    values, _, _ = item_values(ProductItem(product, Quantity(1.0, unit, None), "weighed"))
    return values


def _solve_linear(m: list[list[float]], b: list[float]) -> list[float] | None:
    n = len(b)
    a = [[*row, b[i]] for i, row in enumerate(m)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(a[r][col]))
        if abs(a[pivot][col]) < 1e-12:
            return None
        a[col], a[pivot] = a[pivot], a[col]
        for r in range(n):
            if r != col:
                f = a[r][col] / a[col][col]
                a[r] = [x - f * y for x, y in zip(a[r], a[col], strict=True)]
    return [a[i][n] / a[i][i] for i in range(n)]


def _least_change(
    a: list[list[float]], q0: list[float], e: list[float], r: list[float]
) -> list[float] | None:
    k, n = len(a), len(q0)
    winv = [q0[j] * q0[j] / e[j] for j in range(n)]
    m = [[sum(a[i][j] * winv[j] * a[c][j] for j in range(n)) for c in range(k)] for i in range(k)]
    d = [r[i] - sum(a[i][j] * q0[j] for j in range(n)) for i in range(k)]
    y = _solve_linear(m, d)
    if y is None:
        return None
    return [q0[j] + winv[j] * sum(a[i][j] * y[i] for i in range(k)) for j in range(n)]


def _none(reason: str) -> Solution:
    return Solution(None, {}, reason)


def solve_meal(fixed: list[Item], solve: list[SolveItem], goal: dict[str, float]) -> Solution:
    goals = list(goal)
    if len(solve) < len(goals):
        return _none("fewer_items_than_goals")
    fixed_values = dict.fromkeys(goals, 0.0)
    for item in fixed:
        values, _, _ = item_values(item)
        for n in goals:
            v = values[n]
            if v is None:
                return _none("unknown_value")
            fixed_values[n] += v
    a_full: list[list[float]] = []
    kcal_per_unit: list[float | None] = []
    for s in solve:
        values = per_unit(s.product, s.unit)
        column = [values[n] for n in goals]
        if any(v is None for v in column):
            return _none("unknown_value")
        a_full.append([v for v in column if v is not None])
        kcal_per_unit.append(values["kcal"])
    energy = [(k or 0.0) * s.quantity for k, s in zip(kcal_per_unit, solve, strict=True)]
    weight = energy if all(x > 0 for x in energy) else [1.0] * len(solve)
    lo = [max(0.0, s.min if s.min is not None else 0.0) for s in solve]
    hi = [s.max if s.max is not None else math.inf for s in solve]

    at_bound: dict[int, float] = {}
    by_user = False
    while True:
        free = [j for j in range(len(solve)) if j not in at_bound]
        if len(free) < len(goals):
            return _none("bound_in_the_way" if by_user else "no_non_negative_solution")
        r = [
            goal[n] - fixed_values[n] - sum(a_full[j][i] * v for j, v in at_bound.items())
            for i, n in enumerate(goals)
        ]
        a = [[a_full[j][i] for j in free] for i in range(len(goals))]
        q = _least_change(a, [solve[j].quantity for j in free], [weight[j] for j in free], r)
        if q is None:
            return _none("dependent_goals")
        worst, worst_gap = None, 0.0
        for idx, j in enumerate(free):
            gap = max(lo[j] - q[idx], q[idx] - hi[j], 0.0) / solve[j].quantity
            if gap > worst_gap:
                worst, worst_gap = idx, gap
        if worst is None:
            break
        j = free[worst]
        below = q[worst] < lo[j]
        at_bound[j] = lo[j] if below else hi[j]
        by_user = by_user or not below or lo[j] > 0

    exact = dict(zip(free, q, strict=True)) | at_bound
    meal = dict(fixed_values)
    items = []
    for j, s in enumerate(solve):
        step = SOLVE_STEP[s.unit]
        rounded = round_half_up(exact[j], step)
        if rounded < lo[j]:
            rounded = math.ceil(lo[j] / step) * step
        if rounded > hi[j]:
            rounded = math.floor(hi[j] / step) * step
        for i, n in enumerate(goals):
            meal[n] += a_full[j][i] * rounded
        items.append(Solved(exact[j], rounded))
    return Solution(items, {n: goal[n] - meal[n] for n in goals})
