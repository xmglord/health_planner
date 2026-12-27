"""The rules that build a week of meals (ADR 0011; requirements R9.42)."""

from itertools import pairwise

import pytest

from health_planner.domain.week import (
    Combination,
    DayGoal,
    Line,
    Pantry,
    Want,
    bases,
    fill_day,
    fit,
    plan_week,
)

GOAL = DayGoal(1800, 120, 200, ("breakfast", "lunch", "dinner"))
EGGS, BREAD, CHICKEN, FISH, RICE, SALAD, SHAKE, NUTS = range(1, 9)


def line(pid: int, grams: float, kcal: float, protein: float, spread: float = 0.0) -> Line:
    """Figures per 100 g; the stock is in grams."""
    low, high = grams * (1 - spread), grams * (1 + spread)
    return Line(pid, "g", grams, low, high, kcal / 100, protein / 100, 1.0)


def combo(*lines: Line, times: int = 1) -> Combination:
    return Combination(lines, times)


PAST = {
    "breakfast": [
        combo(line(EGGS, 200, 150, 13), line(BREAD, 100, 250, 8), times=9),
        combo(line(EGGS, 200, 150, 13), line(NUTS, 40, 600, 18), times=3),
    ],
    "lunch": [
        combo(line(CHICKEN, 250, 170, 30, 0.2), line(RICE, 250, 130, 3, 0.3)),
        combo(line(FISH, 250, 160, 24, 0.2), line(SALAD, 200, 60, 2)),
    ],
    "dinner": [
        combo(line(SHAKE, 50, 380, 75), line(BREAD, 100, 250, 8, 0.5), times=4),
        combo(line(SHAKE, 50, 380, 75), line(NUTS, 60, 600, 18, 0.5), times=4),
    ],
}
ALL = frozenset(range(1, 9))


def pantry(buyable: frozenset[int] = ALL) -> Pantry:
    return Pantry({}, dict.fromkeys(ALL, 1000.0), buyable)


def test_a_week_lands_on_its_targets() -> None:
    week = plan_week([GOAL] * 7, PAST, pantry())
    for day in week:
        assert sum(c.kcal for c in day.meals.values()) == pytest.approx(1800, rel=0.05)
        assert set(day.meals) == set(GOAL.meals)


def test_amounts_stay_within_what_was_planned_before() -> None:
    for day in plan_week([GOAL] * 7, PAST, pantry()):
        for meal, c in day.meals.items():
            for x in c.lines:
                known = [y for p in PAST[meal] for y in p.lines if y.product_id == x.product_id]
                assert min(y.low for y in known) - 5 < x.quantity < max(y.high for y in known) + 5


def test_a_meal_that_always_changed_does_not_repeat_the_day_after() -> None:
    week = plan_week([GOAL] * 6, PAST, pantry())
    dishes = [CHICKEN in d.meals["lunch"].products for d in week]
    assert all(a != b for a, b in pairwise(dishes))


def test_the_base_of_a_meal_may_repeat() -> None:
    assert bases(PAST["breakfast"]) == {EGGS, BREAD}
    assert bases(PAST["lunch"]) == frozenset()


def test_only_what_was_eaten_together_is_put_together() -> None:
    eaten = {m: {c.products for c in cs} for m, cs in PAST.items()}
    for day in plan_week([GOAL] * 7, PAST, pantry()):
        for meal, c in day.meals.items():
            assert c.products in eaten[meal]
            assert all(o.products in eaten[meal] for o in day.options[meal])


def test_what_is_gone_and_not_bought_is_not_planned() -> None:
    some = Pantry({FISH: 260.0}, dict.fromkeys(ALL, None), ALL - {FISH})
    week = plan_week([GOAL] * 4, PAST, some)
    assert sum(FISH in d.meals["lunch"].products for d in week) <= 1


def test_the_pantry_comes_before_the_shop() -> None:
    full = Pantry({CHICKEN: 5000.0, RICE: 5000.0}, dict.fromkeys(ALL, 100.0), ALL)
    first = plan_week([GOAL], PAST, full)[0]
    assert CHICKEN in first.meals["lunch"].products


def test_wishes_are_met_as_often_as_asked() -> None:
    week = plan_week([GOAL] * 5, PAST, pantry(), [Want(frozenset({NUTS}), 2)])
    assert sum(any(NUTS in c.products for c in d.meals.values()) for d in week) >= 2
    without = plan_week([GOAL] * 5, PAST, pantry(), avoid=frozenset({NUTS}))
    assert not any(NUTS in c.products for d in without for c in d.meals.values())


def test_a_wish_for_a_day_is_met_that_day() -> None:
    wish = Want(frozenset({FISH}), 1, frozenset({2}))
    for first in (CHICKEN, FISH):
        stock = Pantry({first: 9000.0}, dict.fromkeys(ALL, 500.0), ALL)
        week = plan_week([GOAL] * 4, PAST, stock, [wish])
        assert FISH in week[2].meals["lunch"].products


def test_eating_out_leaves_its_share_free() -> None:
    out = DayGoal(1800, 120, 200, ("breakfast", "dinner"), ("lunch",))
    day = plan_week([out], PAST, pantry())[0]
    assert set(day.meals) == {"breakfast", "dinner"}
    assert 450 < day.free_kcal < 900
    total = sum(c.kcal for c in day.meals.values()) + day.free_kcal
    assert total == pytest.approx(1800, rel=0.12)


def test_other_options_fit_the_rest_of_the_day() -> None:
    day = plan_week([GOAL], PAST, pantry())[0]
    options = day.options["lunch"]
    assert options
    assert day.meals["lunch"].products not in {c.products for c in options}
    others = sum(c.kcal for m, c in day.meals.items() if m != "lunch")
    assert others + options[0].kcal == pytest.approx(1800, rel=0.1)


def test_nothing_accepted_before_plans_nothing() -> None:
    day = plan_week([GOAL], {"breakfast": [], "lunch": [], "dinner": []}, pantry())[0]
    assert (day.meals, day.options) == ({}, {})


def test_amounts_move_only_for_a_real_difference() -> None:
    meal = {"lunch": PAST["lunch"][0]}
    kcal = PAST["lunch"][0].kcal
    assert fit(meal, kcal * 1.005) == meal
    moved = fit(meal, kcal * 1.1)["lunch"]
    assert moved.kcal == pytest.approx(kcal * 1.1, rel=0.02)
    assert all(x.quantity % 5 == 0 for x in moved.lines)


def test_a_day_that_fell_short_is_made_up_for() -> None:
    """The breakfast went without its eggs: the meals ahead take more, or one more food."""
    left = DayGoal(1800, 120, 200, ("lunch", "dinner"), (), 250, 8)
    now = {"lunch": PAST["lunch"][1], "dinner": PAST["dinner"][0]}
    before = 250 + sum(c.kcal for c in now.values())
    ways = fill_day(left, now, PAST, pantry(), frozenset({BREAD}))
    assert ways
    for way in ways:
        after = 250 + sum(c.kcal for c in way.values())
        assert abs(1800 - after) < abs(1800 - before)
        assert set(way) == {"lunch", "dinner"}
    assert len({tuple(way[m].products for m in way) for way in ways}) == len(ways)


def test_a_day_on_target_is_left_alone() -> None:
    now = {"dinner": PAST["dinner"][0]}
    done = DayGoal(1800, 120, 200, ("dinner",), (), 1800 - now["dinner"].kcal, 90)
    assert fill_day(done, now, PAST, pantry()) == []


def test_an_empty_dinner_can_be_filled() -> None:
    left = DayGoal(1800, 120, 200, ("dinner",), (), 1300, 70)
    ways = fill_day(left, {"dinner": Combination(())}, PAST, pantry())
    assert ways[0]["dinner"].lines


def test_with_nothing_to_buy_only_the_pantry_makes_up_for_it() -> None:
    left = DayGoal(1800, 120, 200, ("dinner",), (), 1100, 60)
    now = {"dinner": Combination(PAST["dinner"][0].lines[:1])}
    home = Pantry({NUTS: 500.0}, dict.fromkeys(ALL, None), frozenset())
    ways = fill_day(left, now, PAST, home)
    assert ways
    assert all(BREAD not in way["dinner"].products for way in ways)
