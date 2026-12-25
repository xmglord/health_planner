"""log_body_measurement and update_day (requirements §2.7; R1.12-R1.14, R2.4, R2.15, R2.16).

A weigh-in is only added, never chosen, by log_body_measurement: the first of a diet day counts,
and a later one says which counts so the model asks (R1.13). Choosing belongs to update_day
(R2.4), which also sets what the day turned out to be and closes it. Closing is a marker, not a
lock (R1.14).
"""

from datetime import date, datetime

import sqlalchemy as sa

from health_planner.api import models
from health_planner.db import schema as t
from health_planner.domain.errors import DomainError
from health_planner.service.day_view import day_view
from health_planner.service.writes import day_state, inserted_id, notice

WEIGHT_KG = (30.0, 300.0)  # sane bounds, rule 4 (§2.1)
FAT_PCT = (2.0, 70.0)


def _check(name: str, value: float | None, bounds: tuple[float, float]) -> None:
    if value is not None and not bounds[0] <= value <= bounds[1]:
        raise DomainError(
            "out_of_range", f"{name} {value:g} is outside {bounds[0]:g}-{bounds[1]:g}"
        )


def _weigh_in(row: sa.Row[object]) -> models.WeighIn:
    return models.WeighIn.model_validate(row, from_attributes=True)


def log_body_measurement(
    conn: sa.Connection,
    day: date,
    measured_at: datetime,
    weight_kg: float,
    fat_pct: float | None,
    muscle_pct: float | None,
    visceral_fat: float | None,
    condition: str,
) -> models.BodyResult:
    _check("weight_kg", weight_kg, WEIGHT_KG)
    _check("fat_pct", fat_pct, FAT_PCT)
    _check("muscle_pct", muscle_pct, (0.0, 100.0))
    b = t.body_measurement
    counting = conn.execute(
        sa.select(b.c.id).where(b.c.day == day, b.c.counts_for_day.is_(True))
    ).scalar_one_or_none()
    new_id = inserted_id(
        conn.execute(
            sa.insert(b).values(
                day=day,
                measured_at=measured_at,
                weight_kg=weight_kg,
                fat_pct=fat_pct,
                muscle_pct=muscle_pct,
                visceral_fat=visceral_fat,
                condition=condition,
                counts_for_day=counting is None,
            )
        )
    )
    warnings = []
    if counting is not None:
        warnings.append(
            notice(
                "multiple_weigh_ins",
                "the day already has a weigh-in, which still counts; ask the user which one "
                "should, and set it with update_day",
                counting_weigh_in_id=counting,
                new_weigh_in_id=new_id,
            )
        )
    row = conn.execute(sa.select(b).where(b.c.id == new_id)).one()
    return models.BodyResult(
        measurement=_weigh_in(row),
        counting_weigh_in_id=counting if counting is not None else new_id,
        warnings=warnings,
    )


def correct_weigh_in(
    conn: sa.Connection,
    day: date,
    weigh_in_id: int,
    replacement: dict[str, float | None] | None,
    now: datetime,
) -> None:
    """Replace a weigh-in typed wrong, or take it back when there is no replacement (R2.21). The
    wrong row is kept, marked. A replacement keeps the moment, the condition and whether it
    counts; when the one that counted goes, the first left that day counts (R1.13)."""
    b = t.body_measurement
    old = conn.execute(sa.select(b).where(b.c.id == weigh_in_id)).one_or_none()
    if old is None or old.day != day or old.removed_at is not None:
        raise DomainError("not_found", f"weigh-in {weigh_in_id} is not one of {day}")
    if replacement is not None:
        _check("weight_kg", replacement["weight_kg"], WEIGHT_KG)
        _check("fat_pct", replacement["fat_pct"], FAT_PCT)
        _check("muscle_pct", replacement["muscle_pct"], (0.0, 100.0))
    conn.execute(sa.update(b).where(b.c.id == old.id).values(removed_at=now, counts_for_day=False))
    if replacement is not None:
        conn.execute(
            sa.insert(b).values(
                day=day,
                measured_at=old.measured_at,
                condition=old.condition,
                counts_for_day=old.counts_for_day,
                **replacement,
            )
        )
    elif old.counts_for_day:
        first = conn.execute(
            sa.select(b.c.id)
            .where(b.c.day == day, b.c.removed_at.is_(None))
            .order_by(b.c.measured_at, b.c.id)
            .limit(1)
        ).scalar_one_or_none()
        conn.execute(sa.update(b).where(b.c.id == first).values(counts_for_day=True))


def first_weigh_in(conn: sa.Connection) -> date | None:
    b = t.body_measurement
    day: date | None = conn.execute(
        sa.select(sa.func.min(b.c.day)).where(b.c.counts_for_day.is_(True))
    ).scalar_one()
    return day


def update_day(
    conn: sa.Connection,
    day: date,
    planned_type: str | None,
    actual_type: str | None,
    flags: models.Flags | None,
    close: bool,
    counting_weigh_in: int | None,
    now: datetime,
) -> models.DayResult:
    if (
        planned_type is None
        and actual_type is None
        and flags is None
        and not close
        and counting_weigh_in is None
    ):
        raise DomainError("invalid_argument", "nothing to update")
    b = t.body_measurement
    if counting_weigh_in is not None:
        chosen = conn.execute(sa.select(b).where(b.c.id == counting_weigh_in)).one_or_none()
        if chosen is None or chosen.removed_at is not None:
            raise DomainError("not_found", f"weigh-in {counting_weigh_in} does not exist")
        if chosen.day != day:
            raise DomainError(
                "invalid_argument", f"weigh-in {counting_weigh_in} belongs to {chosen.day}"
            )
    existing = conn.execute(sa.select(t.day).where(t.day.c.date == day)).one_or_none()
    if existing is None:
        conn.execute(sa.insert(t.day).values(date=day))
        was_closed = False
    else:
        was_closed = existing.closed_at is not None
    values: dict[str, object] = {}
    if planned_type is not None:
        values["planned_type"] = planned_type
    if actual_type is not None:
        values["actual_type"] = actual_type
    if flags is not None:
        if flags.travel is not None:
            values["flag_travel"] = flags.travel
        if flags.atypical is not None:
            values["flag_atypical"] = flags.atypical
    if close and not was_closed:
        values["closed_at"] = now
    if values:
        conn.execute(sa.update(t.day).where(t.day.c.date == day).values(**values))
    if counting_weigh_in is not None:
        conn.execute(sa.update(b).where(b.c.day == day).values(counts_for_day=False))
        conn.execute(sa.update(b).where(b.c.id == counting_weigh_in).values(counts_for_day=True))
    view = day_view(conn, day)
    warnings = []
    if was_closed and (actual_type is not None or flags is not None):
        warnings.append(notice("day_closed", f"{day} had been closed; its totals may change"))
    return models.DayResult(state=day_state(view), warnings=warnings)
