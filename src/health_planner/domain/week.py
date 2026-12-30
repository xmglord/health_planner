"""A week of meals out of meals accepted before (ADR 0011; requirements R9.42-R9.45).

No model takes part. Each day picks one past combination per meal, or a main dish with the sides
of another, so that the day lands on its target with what the pantry has. Amounts only move
between the least and the most that was planned of that food in that meal: a proposal never
invents a portion. Days are filled in order and each one leaves the pantry as the next finds it.
"""

import math
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import product as every

STEP = 5.0  # grams and millilitres a person can weigh without fuss
CORE_SHARE = 0.5  # in more than half of a meal's past, it is its base and may repeat daily
PER_MEAL = 12  # combinations of a meal weighed against the others of its day
OPTIONS = 4
CLOSE = 0.01  # of the day: nearer than this, the usual amounts stay

# What a proposal gives up, in points. One point is 1% of the day's energy.
PROTEIN_G = 0.25  # per gram under the target or over the ceiling
AGAIN = 5.0  # the same dish the day before
REPEATED = 3.0  # each other time that week
SAME_DAY = 4.0  # each food in two meals of a day
PACKAGE = 1.5  # each package to buy
NEW = 1.0  # a main dish with the sides of another
USUAL = 0.4  # back, each time it was eaten before, up to USUAL_TIMES
USUAL_TIMES = 5
EXTRA = 2.0  # a food added to a meal of today
CHANGED = 6.0  # a meal of today swapped for another
WANTED = 60.0  # back, for what the user asked for


@dataclass(frozen=True)
class Line:
    """A food in a meal, with what one unit of it brings."""

    product_id: int
    unit: str
    quantity: float
    low: float
    high: float
    kcal: float
    protein_g: float
    stock: float  # of the pantry's own unit

    @property
    def moves(self) -> bool:
        return self.unit in ("g", "ml") and self.low < self.high

    def energy(self) -> float:
        return self.kcal * self.quantity


@dataclass(frozen=True)
class Combination:
    lines: tuple[Line, ...]
    times: int = 1  # 0 for one made here

    @property
    def products(self) -> frozenset[int]:
        return frozenset(line.product_id for line in self.lines)

    @property
    def kcal(self) -> float:
        return sum(line.energy() for line in self.lines)

    @property
    def protein_g(self) -> float:
        return sum(line.protein_g * line.quantity for line in self.lines)


@dataclass(frozen=True)
class DayGoal:
    kcal: float
    protein_g: float
    protein_g_max: float
    meals: tuple[str, ...]  # to propose
    out: tuple[str, ...] = ()  # eaten out: their share of the day is left free
    kcal_taken: float = 0.0  # already decided that day
    protein_taken_g: float = 0.0


@dataclass(frozen=True)
class Pantry:
    stock: Mapping[int, float]
    package: Mapping[int, float | None]
    buyable: frozenset[int]


@dataclass(frozen=True)
class Want:
    """At least so many times in the week, any of these."""

    products: frozenset[int]
    times: int = 1
    days: frozenset[int] = frozenset()  # by their place in the week; empty is any

    def open_on(self, day: int) -> bool:
        return self.times > 0 and (not self.days or day in self.days)


@dataclass(frozen=True)
class DayPlan:
    meals: dict[str, Combination]
    options: dict[str, list[Combination]]
    free_kcal: float  # what is left for the meals eaten out


def main_dish(c: Combination) -> Line:
    return max(c.lines, key=lambda x: x.protein_g * x.quantity)


def bases(past: Sequence[Combination]) -> frozenset[int]:
    total = sum(c.times for c in past)
    seen = Counter[int]()
    for c in past:
        for pid in c.products:
            seen[pid] += c.times
    return frozenset(p for p, n in seen.items() if n > CORE_SHARE * total)


def with_other_sides(past: Sequence[Combination]) -> list[Combination]:
    """Every main dish with the sides of every other. Only for a meal without a base: the ones
    with a base already vary by what goes with it."""
    if not past or bases(past):
        return list(past)
    known = {c.products for c in past}
    out = list(past)
    for c in past:
        dish = main_dish(c)
        for other in past:
            sides = [x for x in other.lines if x is not main_dish(other)]
            made = Combination((dish, *sides), 0)
            repeated = dish.product_id in {x.product_id for x in sides}
            if repeated or made.products in known:
                continue
            known.add(made.products)
            out.append(made)
    return out


def _bought(c: Combination, pantry: Pantry, left: Mapping[int, float]) -> int | None:
    """Packages to buy for a meal; None when it lacks something that is not bought."""
    packages = 0
    for line in c.lines:
        need = line.stock * line.quantity
        short = need - max(left.get(line.product_id, 0.0), 0.0)
        # A few grams under a rounded stock are not a reason to go shopping.
        if short <= max(0.02 * need, 1e-9):
            continue
        if line.product_id not in pantry.buyable:
            return None
        size = pantry.package.get(line.product_id)
        packages += math.ceil(short / size) if size else 1
    return packages


def _use(c: Combination, pantry: Pantry, left: dict[int, float]) -> None:
    for line in c.lines:
        pid, need = line.product_id, line.stock * line.quantity
        have = max(left.get(pid, 0.0), 0.0)
        size = pantry.package.get(pid)
        if need > have:
            have += math.ceil((need - have) / size) * size if size else need - have
        left[pid] = have - need


def fit(meals: Mapping[str, Combination], kcal: float) -> dict[str, Combination]:
    """Move the amounts that may move towards an energy, the largest first."""
    out = dict(meals)
    gap = kcal - sum(c.kcal for c in out.values())
    moving = sorted(
        ((m, i) for m, c in out.items() for i, x in enumerate(c.lines) if x.moves and x.kcal > 0),
        key=lambda at: -out[at[0]].lines[at[1]].energy(),
    )
    for meal, i in moving:
        if abs(gap) < CLOSE * kcal:
            break
        lines = list(out[meal].lines)
        x = lines[i]
        target = STEP * round((x.quantity + gap / x.kcal) / STEP)
        value = min(max(target, STEP * math.ceil(x.low / STEP)), STEP * math.floor(x.high / STEP))
        if value <= 0 or abs(value - x.quantity) < 1e-9:
            continue
        lines[i] = replace(x, quantity=value)
        gap -= (value - x.quantity) * x.kcal
        out[meal] = replace(out[meal], lines=tuple(lines))
    return out


class _Week:
    def __init__(
        self,
        past: Mapping[str, Sequence[Combination]],
        pantry: Pantry,
        wants: Sequence[Want],
        avoid: frozenset[int],
    ) -> None:
        self.pantry = pantry
        self.wants = list(wants)
        self.base = {m: bases(cs) for m, cs in past.items()}
        self.usual = {
            m: _median([c.kcal for c in cs for _ in range(c.times)]) for m, cs in past.items()
        }
        self.choices = {
            m: [c for c in with_other_sides(cs) if not c.products & avoid] for m, cs in past.items()
        }
        # How much a meal varies on its own says how much a repetition matters in it.
        self.varied = {m: len(cs) / max(sum(c.times for c in cs), 1) for m, cs in past.items()}
        self.left = dict(pantry.stock)
        self.today = 0
        self.served: dict[str, list[frozenset[int]]] = {m: [] for m in past}

    def cost(self, meal: str, c: Combination) -> float | None:
        packages = _bought(c, self.pantry, self.left)
        if packages is None:
            return None
        dish = c.products - self.base[meal]
        served = self.served[meal]
        again = sum(1 for d in served if d & dish) if dish else 0
        points = PACKAGE * packages - USUAL * min(c.times, USUAL_TIMES)
        points += self.varied[meal] * REPEATED * again + (NEW if c.times == 0 else 0.0)
        if dish and served and served[-1] & dish:
            points += self.varied[meal] * AGAIN
        points -= sum(WANTED for w in self._open() if w.products & c.products)
        return points

    def short_list(self, meal: str) -> list[tuple[float, Combination]]:
        rated = [
            (p, c) for c in self.choices.get(meal, []) if (p := self.cost(meal, c)) is not None
        ]
        rated.sort(key=lambda x: x[0])
        # Some of each size: the cheapest twelve could all be too small for the day.
        best = rated[: PER_MEAL // 2]
        rest = sorted(rated[PER_MEAL // 2 :], key=lambda x: x[1].kcal)
        step = max(len(rest) / (PER_MEAL - len(best)), 1.0)
        picked = [rest[int(i * step)] for i in range(PER_MEAL) if int(i * step) < len(rest)]
        return best + picked[: PER_MEAL - len(best)]

    def free(self, goal: DayGoal) -> float:
        whole = sum(self.usual.get(m) or 0.0 for m in (*goal.meals, *goal.out))
        out = sum(self.usual.get(m) or 0.0 for m in goal.out)
        if not whole:
            return 0.0
        return max(goal.kcal - goal.kcal_taken, 0.0) * out / whole

    def rate(self, goal: DayGoal, free: float, meals: Mapping[str, Combination]) -> float:
        kcal = sum(c.kcal for c in meals.values()) + goal.kcal_taken + free
        protein = sum(c.protein_g for c in meals.values()) + goal.protein_taken_g
        protein += goal.protein_g * free / goal.kcal
        off = max(goal.protein_g - protein, protein - goal.protein_g_max, 0.0)
        return 100 * abs(kcal - goal.kcal) / goal.kcal + PROTEIN_G * off

    def day(self, goal: DayGoal) -> DayPlan:
        free = self.free(goal)
        room = goal.kcal - goal.kcal_taken - free
        lists = {m: self.short_list(m) for m in goal.meals}
        lists = {m: x for m, x in lists.items() if x}
        meals = list(lists)
        best: tuple[float, dict[str, Combination]] | None = None
        ranked = sorted(
            (
                (self._rough(goal, free, room, chosen) + self._together(chosen), chosen)
                for chosen in every(*(lists[m] for m in meals))
            ),
            key=lambda x: x[0],
        )
        for _, chosen in ranked[:40]:
            fitted = fit(dict(zip(meals, (c for _, c in chosen), strict=True)), room)
            points = sum(p for p, _ in chosen) + self._together(chosen)
            points += self.rate(goal, free, fitted)
            if best is None or points < best[0]:
                best = (points, fitted)
        served = best[1] if best else {}
        options = {m: self._options(goal, free, room, served, m, lists[m]) for m in served}
        for meal, c in served.items():
            _use(c, self.pantry, self.left)
            self.served[meal].append(c.products - self.base[meal])
        served_foods = frozenset[int]().union(*(c.products for c in served.values()))
        self.wants = [
            replace(w, times=w.times - 1)
            if w.open_on(self.today) and w.products & served_foods
            else w
            for w in self.wants
        ]
        self.today += 1
        return DayPlan(served, options, free)

    def _open(self) -> list[Want]:
        return [w for w in self.wants if w.open_on(self.today)]

    def _together(self, chosen: Sequence[tuple[float, Combination]]) -> float:
        """What a day's meals say of each other: food served twice, and a wish met too often."""
        seen = Counter(pid for _, c in chosen for pid in c.products)
        points = SAME_DAY * sum(n - 1 for n in seen.values())
        for w in self._open():
            met = sum(1 for _, c in chosen if w.products & c.products)
            points += WANTED * max(met - 1, 0)  # once a day is enough
        return points

    def _rough(
        self, goal: DayGoal, free: float, room: float, chosen: Sequence[tuple[float, Combination]]
    ) -> float:
        """The same, before moving amounts: what they can still give is taken as given."""
        kcal = low = high = protein = points = 0.0
        for p, c in chosen:
            points += p
            protein += c.protein_g
            for x in c.lines:
                kcal += x.energy()
                low += x.kcal * (x.low if x.moves else x.quantity)
                high += x.kcal * (x.high if x.moves else x.quantity)
        off = max(low - room, room - high, 0.0)
        protein += goal.protein_taken_g + goal.protein_g * free / goal.kcal
        lacks = max(goal.protein_g - protein, protein - goal.protein_g_max, 0.0)
        return points + 100 * off / goal.kcal + PROTEIN_G * lacks

    def _options(
        self,
        goal: DayGoal,
        free: float,
        room: float,
        served: Mapping[str, Combination],
        meal: str,
        rated: Sequence[tuple[float, Combination]],
    ) -> list[Combination]:
        """Other ways to fill one meal with the rest of the day as it is."""
        others = {m: c for m, c in served.items() if m != meal}
        left = room - sum(c.kcal for c in others.values())
        out: list[tuple[float, Combination]] = []
        for points, c in rated:
            if c.products == served[meal].products:
                continue
            fitted = fit({meal: c}, left)[meal]
            out.append((points + self.rate(goal, free, others | {meal: fitted}), fitted))
        out.sort(key=lambda x: x[0])
        return [c for _, c in out[:OPTIONS]]


def _extras(week: _Week, meal: str, now: Combination, taken: frozenset[int]) -> list[Combination]:
    """The meal as it is with one more food, of those that went with it before."""
    out, seen = [], set(now.products) | taken
    for c in sorted(week.choices.get(meal, []), key=lambda c: -c.times):
        for line in c.lines:
            if line.product_id not in seen:
                seen.add(line.product_id)
                out.append(Combination((*now.lines, line), 0))
    return out


def fill_day(
    goal: DayGoal,
    now: Mapping[str, Combination],
    past: Mapping[str, Sequence[Combination]],
    pantry: Pantry,
    already: frozenset[int] = frozenset(),
    ways: int = 3,
) -> list[dict[str, Combination]]:
    """Ways to end a day nearer its target with the meals still ahead, changing them the least:
    other amounts, one more food, or another meal. `now` may hold a meal with nothing in it.
    Empty when nothing gets nearer than the plan as it is."""
    week = _Week(past, pantry, (), frozenset())
    free = week.free(goal)
    room = goal.kcal - goal.kcal_taken - free
    lists: list[list[tuple[float, Combination]]] = []
    for meal, c in now.items():
        others = already | {p for m, x in now.items() if m != meal for p in x.products}
        rated = [(0.0, c)]
        for extra in _extras(week, meal, c, frozenset(others)):
            packages = _bought(Combination(extra.lines[-1:]), pantry, week.left)
            if packages is not None:
                rated.append((EXTRA + PACKAGE * packages, extra))
        swaps = [
            (points + CHANGED, x)
            for points, x in week.short_list(meal)
            if x.products != c.products and not x.products & others
        ]
        lists.append(rated[: PER_MEAL + 1] + swaps[: PER_MEAL // 2])
    as_is = week.rate(goal, free, now)
    ranked = sorted(
        ((week._rough(goal, free, room, x) + week._together(x), x) for x in every(*lists)),
        key=lambda x: x[0],
    )
    found: list[tuple[float, dict[str, Combination]]] = []
    for _, chosen in ranked[:60]:
        fitted = fit(dict(zip(now, (c for _, c in chosen), strict=True)), room)
        rate = week.rate(goal, free, fitted)
        if rate < as_is - 1:
            found.append((rate + sum(p for p, _ in chosen) + week._together(chosen), fitted))
    found.sort(key=lambda x: x[0])
    out: list[dict[str, Combination]] = []
    for _, way in found:
        if all(any(way[m].products != o[m].products for m in way) for o in out):
            out.append(way)
        if len(out) == ways:
            break
    return out


def _median(values: Sequence[float]) -> float:
    if not values:
        return 0.0
    ordered, n = sorted(values), len(values)
    return (ordered[(n - 1) // 2] + ordered[n // 2]) / 2


def plan_week(
    goals: Sequence[DayGoal],
    past: Mapping[str, Sequence[Combination]],
    pantry: Pantry,
    wants: Sequence[Want] = (),
    avoid: frozenset[int] = frozenset(),
) -> list[DayPlan]:
    week = _Week(past, pantry, wants, avoid)
    return [week.day(goal) for goal in goals]
