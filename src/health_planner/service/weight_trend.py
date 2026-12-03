"""get_weight_trend and the moving average of get_day (requirements §2.7, R2.20).

A bioimpedance scale is noisy from one morning to the next, above all in body fat and muscle, so
the user compares means, not weigh-ins. Every figure is computed here from the counting weigh-in
of each diet day (R1.13); the model reads them and adds nothing up (rule 1).

Two trends live side by side and are named apart: the trailing mean the user asked for, and the
exponentially smoothed weight with its 28-day slope that the target estimator reads (§5).
"""

from datetime import date, timedelta
from typing import Any

import sqlalchemy as sa

from health_planner.api import models
from health_planner.db import schema as t
from health_planner.domain import targets as rules
from health_planner.domain.errors import DomainError
from health_planner.domain.units import round_half_up

METRICS = ("weight_kg", "fat_pct", "muscle_pct", "visceral_fat")
DAY_WINDOW = 7  # get_day's moving average
MAX_RANGE_DAYS = 366


def _counting(conn: sa.Connection, from_day: date | None, to_day: date) -> dict[date, Any]:
    b = t.body_measurement
    query = sa.select(b).where(b.c.counts_for_day.is_(True), b.c.day <= to_day)
    if from_day is not None:
        query = query.where(b.c.day >= from_day)
    return {row.day: row for row in conn.execute(query.order_by(b.c.day, b.c.id)).all()}


def _days(from_day: date, to_day: date) -> list[date]:
    return [from_day + timedelta(i) for i in range((to_day - from_day).days + 1)]


def _r(x: float | None, step: float = 0.01) -> float | None:
    return None if x is None else round_half_up(x, step)


def _series(rows: dict[date, Any], days: list[date], metric: str) -> list[float | None]:
    return [getattr(rows[d], metric) if d in rows else None for d in days]


def _window_mean(rows: dict[date, Any], days: list[date], window: int) -> models.MovingAverage:
    """The mean over `days`, the last `window` of them, per metric."""
    metrics = {}
    for m in METRICS:
        mean = rules.moving_average(_series(rows, days, m), window)[-1]
        metrics[m] = models.MetricMean(mean=_r(mean.mean), n=mean.n)
    return models.MovingAverage(from_day=days[0], to_day=days[-1], metrics=metrics)


def moving_average(conn: sa.Connection, day: date) -> models.MovingAverage:
    """The 7 days ending on `day`, for get_day."""
    days = _days(day - timedelta(DAY_WINDOW - 1), day)
    return _window_mean(_counting(conn, days[0], day), days, DAY_WINDOW)


def get_weight_trend(
    conn: sa.Connection, from_day: date, to_day: date, window: int
) -> models.WeightTrendResult:
    if from_day > to_day:
        raise DomainError("invalid_argument", "from_day is after to_day")
    if (to_day - from_day).days + 1 > MAX_RANGE_DAYS:
        raise DomainError("invalid_argument", f"at most {MAX_RANGE_DAYS} days")
    low, high = rules.AVERAGE_WINDOW_DAYS
    if not low <= window <= high:
        raise DomainError("invalid_argument", f"window_days is {low}-{high}")

    # The whole history: the smoothed weight depends on every weigh-in before the range.
    rows = _counting(conn, None, to_day)
    first = min([*rows, from_day - timedelta(2 * window - 1)])
    history = _days(first, to_day)
    offset = (from_day - first).days

    means = {m: rules.moving_average(_series(rows, history, m), window) for m in METRICS}
    smoothed = rules.weight_trend(_series(rows, history, "weight_kg"))
    days = []
    for i, d in enumerate(history[offset:], start=offset):
        row = rows.get(d)
        days.append(
            models.TrendDay(
                day=d,
                weigh_in={m: getattr(row, m) for m in METRICS} if row is not None else None,
                moving_average={
                    m: models.MetricMean(mean=_r(means[m][i].mean), n=means[m][i].n)
                    for m in METRICS
                },
                smoothed_weight_kg=_r(smoothed[i]),
            )
        )

    last_two = history[-2 * window :]
    changes = {m: rules.window_change(_series(rows, last_two, m), window) for m in METRICS}
    summary = models.WindowComparison(
        current=_window_mean(rows, last_two[window:], window),
        previous=_window_mean(rows, last_two[:window], window),
        difference={m: _r(c.difference) for m, c in changes.items()},
        weight_kg_per_week=_r(changes["weight_kg"].per_week),
    )

    tail = smoothed[-rules.WINDOW_DAYS :]
    slope = None
    if len(tail) == rules.WINDOW_DAYS and None not in tail:
        slope = rules.ols_slope([x for x in tail if x is not None]) * 7
    return models.WeightTrendResult(
        from_day=from_day,
        to_day=to_day,
        window_days=window,
        days=days,
        summary=summary,
        smoothed=models.SmoothedTrend(
            weight_kg=_r(smoothed[-1]), kg_per_week=_r(slope), window_days=rules.WINDOW_DAYS
        ),
    )
