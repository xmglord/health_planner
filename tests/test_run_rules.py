"""The running rules R1-R8 (ADR 0007; requirements R8.26-R8.30). Fictional figures."""

from datetime import date, timedelta

import pytest

from health_planner.domain.runs import Kind, Rules, Run, limits, longest, next_run, week_limit

DAY = date(2030, 3, 15)
RULES = Rules()


def easy(ago: int, minutes: float = 30, under: float | None = 1.0, one_off: bool = False) -> Run:
    return Run(DAY - timedelta(ago), "easy", minutes * 130, minutes * 60, under, one_off=one_off)


def long(ago: int, km: float) -> Run:
    return Run(DAY - timedelta(ago), "long", km * 1000)


def intervals(ago: int, repeats: int, well: bool | None) -> Run:
    return Run(DAY - timedelta(ago), "intervals", 5000, repeats=repeats, as_planned=well)


@pytest.mark.parametrize(
    ("history", "outcome", "minutes"),
    [
        ([], "start", 30),
        ([easy(3)], "progress", 35),
        ([easy(3, under=0.8)], "hold", 30),
        ([easy(3, under=None)], "hold", 30),  # nobody measured it
        ([easy(3), easy(6, under=0.5)], "hold", 30),  # one of that week went over
        ([easy(3), easy(12, under=0.5)], "progress", 35),
        ([easy(14, 40)], "hold_gap", 40),
        ([easy(40, 50)], "start", 30),
        ([easy(3, 60)], "hold_max", 60),
        ([easy(3, 34.2)], "progress", 40),  # what the watch cut is rounded to its step
        ([easy(2, 20, one_off=True), easy(7, 35)], "progress", 40),
    ],
)
def test_easy_runs_progress_by_time(history: list[Run], outcome: str, minutes: int) -> None:
    n = next_run("easy", history, DAY, RULES)
    assert (n.outcome, n.main_s) == (outcome, minutes * 60)


@pytest.mark.parametrize(
    ("history", "outcome", "km"),
    [
        ([], "start", 5.0),
        ([long(7, 6.0)], "progress", 6.6),
        ([long(7, 6.05)], "progress", 6.6),  # 6.655: down, never over the ten percent
        ([long(14, 7.2)], "hold_gap", 7.2),
        ([long(7, 9.6)], "progress", 10.0),
        ([long(7, 11.0)], "hold_max", 10.0),
        ([easy(5)], "capped", 4.2),  # the longest of the month was 3.9 km
    ],
)
def test_the_long_run_grows_under_its_cap(history: list[Run], outcome: str, km: float) -> None:
    n = next_run("long", history, DAY, RULES)
    assert n.outcome == outcome
    assert n.distance_m == pytest.approx(km * 1000)
    top = longest(history, DAY)
    assert top is None or n.distance_m is None or n.distance_m <= 1.1 * top + 1e-6


@pytest.mark.parametrize(
    ("history", "outcome", "repeats"),
    [
        ([], "start", 4),
        ([intervals(7, 4, True)], "progress", 5),
        ([intervals(7, 4, False)], "hold", 4),
        ([intervals(7, 4, None)], "hold", 4),
        ([intervals(7, 6, True)], "hold_max", 6),
        ([intervals(15, 5, True)], "hold_gap", 5),
    ],
)
def test_intervals_progress_by_repeats(history: list[Run], outcome: str, repeats: int) -> None:
    n = next_run("intervals", history, DAY, RULES)
    assert (n.outcome, n.repeats) == (outcome, repeats)


def test_a_run_of_no_kind_counts_only_as_distance() -> None:
    other = Run(DAY - timedelta(4), None, 8000)
    assert longest([other], DAY) == 8000
    kinds: tuple[Kind, ...] = ("easy", "long", "intervals")
    assert [next_run(k, [other], DAY, RULES).outcome for k in kinds] == ["start"] * 3


def test_limits_come_from_the_settings_of_the_watch() -> None:
    normal = limits(190, 133)
    assert (normal.easy_cap, normal.easy_back) == (133, 125)
    assert (normal.work_low, normal.work_high, normal.recovery_high) == (171, 180, 133)
    # A maximum nobody has come near is not what intervals are measured against.
    seen = limits(200, 140, highest_seen=180)
    assert (seen.easy_cap, seen.work_low, seen.work_high) == (140, 162, 171)
    assert limits(190, 133, highest_seen=186) == normal


def test_a_week_does_not_jump() -> None:
    monday = date(2030, 3, 11)
    steady = [Run(monday - timedelta(7 * n - 1), "easy", 10_000) for n in range(1, 5)]
    assert week_limit(steady, monday) == pytest.approx(13_000)
    in_bed = steady[1:]  # nothing last week: the month is the base
    assert week_limit(in_bed, monday) == pytest.approx(1.3 * 7_500)
    assert week_limit([], monday) is None
