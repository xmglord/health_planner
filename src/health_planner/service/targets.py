"""Target sets the operator writes by hand (method `manual`), outside the import.

A temporary block (2026-12-02) raises protein for a few weeks and then restores the values in force
before it. Both are sets effective from a future day, written with a reason in `inputs`; get_day
resolves each day type to the latest set that has it, so nothing else changes.
"""

from datetime import date, datetime, timedelta
from typing import Any, get_args

import sqlalchemy as sa

from health_planner.api.models import DayTypeName
from health_planner.db import schema as t
from health_planner.domain.errors import DomainError
from health_planner.domain.targets import manual_protein, weight_trend
from health_planner.service.day_view import target_for
from health_planner.service.writes import inserted_id

FIELDS = ("kcal", "protein_g", "protein_g_max", "fat_g_min")


def targets_on(conn: sa.Connection, day: date) -> dict[str, dict[str, float | None]]:
    """The values in force on day for every day type that has a target."""
    out = {}
    for day_type in get_args(DayTypeName):
        target = target_for(conn, day, day_type)
        if target is not None:
            out[day_type] = target.model_dump()
    return out


def trend_weight(conn: sa.Connection, as_of: date) -> float:
    """The weight trend on as_of from the weigh-ins that count for their day (architecture §5)."""
    rows = conn.execute(
        sa.select(t.body_measurement.c.day, t.body_measurement.c.weight_kg).where(
            t.body_measurement.c.counts_for_day, t.body_measurement.c.day <= as_of
        )
    ).all()
    if not rows:
        raise DomainError("invalid_argument", "no weigh-in to compute the trend from")
    by_day = {r.day: r.weight_kg for r in rows}
    first = min(by_day)
    span = (as_of - first).days + 1
    trend = weight_trend([by_day.get(first + timedelta(i)) for i in range(span)])
    latest = trend[-1]
    if latest is None:  # unreachable: the first day has a weigh-in
        raise DomainError("invalid_argument", "no weigh-in to compute the trend from")
    return latest


def _check_future(effective_from: date, today: date) -> None:
    if effective_from <= today:
        raise DomainError(
            "invalid_argument",
            f"a manual set starts after today ({today}); {effective_from} would rewrite days "
            "already logged",
        )


def plan_protein(
    conn: sa.Connection, effective_from: date, per_kg: float, today: date
) -> dict[str, Any]:
    _check_future(effective_from, today)
    before = targets_on(conn, effective_from)
    if not before:
        raise DomainError("invalid_argument", f"no targets in force on {effective_from}")
    weight = trend_weight(conn, today)
    result = manual_protein(before, per_kg, weight)
    return {
        "before": before,
        "after": result["targets"],
        "adjustments": result["adjustments"],
        "inputs": {
            "protein_g_per_kg": per_kg,
            "trend_weight_kg": round(weight, 2),
            "trend_as_of": today.isoformat(),
            "protein_g_unbounded": result["protein_g"],
        },
    }


def plan_restore(
    conn: sa.Connection, effective_from: date, like: date, today: date
) -> dict[str, Any]:
    _check_future(effective_from, today)
    if like >= effective_from:
        raise DomainError("invalid_argument", "the values to restore come from an earlier day")
    return {
        "before": targets_on(conn, effective_from),
        "after": targets_on(conn, like),
        "adjustments": [],
        "inputs": {"restores_values_of": like.isoformat()},
    }


def write_set(
    conn: sa.Connection,
    effective_from: date,
    planned: dict[str, Any],
    reason: str,
    now: datetime,
) -> int:
    if not reason.strip():
        raise DomainError("invalid_argument", "a manual set needs a reason")
    set_id = inserted_id(
        conn.execute(
            sa.insert(t.target_set).values(
                effective_from=effective_from,
                method="manual",
                inputs=planned["inputs"]
                | {"reason": reason, "adjustments": planned["adjustments"]},
                accepted_at=now,
            )
        )
    )
    for day_type, values in sorted(planned["after"].items()):
        conn.execute(
            sa.insert(t.target_by_day_type).values(
                target_set_id=set_id, day_type=day_type, **{f: values[f] for f in FIELDS}
            )
        )
    return set_id
