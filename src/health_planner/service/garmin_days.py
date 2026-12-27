"""The weeks that passed, as the watch recorded them (requirement R9.60).

What was done and its sets are here already; Garmin is asked for how each activity went as a whole
and for the walks, a week at a time and only when a person looks at it (ADR 0008). A week read
after it ended is not asked for again.
"""

from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

import sqlalchemy as sa
from pydantic import BaseModel, Field

from health_planner.api import training as api
from health_planner.db import schema as t
from health_planner.domain.errors import DomainError
from health_planner.service import runs, training
from health_planner.service.garmin import Summary, Watch

AGAIN = timedelta(minutes=10)  # a week under way is not read more often than this
SETTLED = timedelta(days=2)  # the watch may take a while to pass on what it has


class Figures(BaseModel):
    """An activity as a whole."""

    activity_id: int
    started_at: str = Field(description="The watch's local time")
    kind: Literal["strength", "run", "walk", "other"]
    name: str = Field(description="As the watch calls it")
    duration_s: float
    distance_m: float
    kcal: int | None
    avg_hr: int | None
    max_hr: int | None


class PastSession(BaseModel):
    done: api.SessionDone
    figures: Figures | None = Field(description="Null when it was not read from the watch")


class PastRun(BaseModel):
    done: runs.RunDone
    figures: Figures | None


class PastDay(BaseModel):
    day: date
    sessions: list[PastSession]
    runs: list[PastRun]
    others: list[Figures] = Field(
        description="Recorded and not stored with its sets or as a run, or of another sport"
    )
    walks: list[Figures] = Field(description="They count neither as runs nor as training")


class PastWeek(BaseModel):
    monday: date
    days: list[PastDay] = Field(description="Until today")
    first: date | None = Field(description="The first day with something stored: nothing before")
    complete: bool = Field(description="False: Garmin did not answer, so something may be missing")


def _wanted(conn: sa.Connection, monday: date, now: datetime, today: date) -> bool:
    w = t.garmin_week
    read_at = conn.execute(sa.select(w.c.read_at).where(w.c.monday == monday)).scalar_one_or_none()
    if read_at is None:
        return True
    read_at = read_at.replace(tzinfo=UTC)  # SQLite gives it back without its zone
    ended = today - (now - read_at) >= monday + timedelta(6) + SETTLED
    return not ended and now - read_at >= AGAIN


def _keep(
    conn: sa.Connection, monday: date, sunday: date, found: Iterable[Summary], now: datetime
) -> None:
    """The week as Garmin has it now: what was deleted there leaves, too."""
    a, w = t.garmin_activity, t.garmin_week
    rows = [
        {
            "garmin_activity_id": x.id,
            "day": date.fromisoformat(x.started_at[:10]),
            "started_at": x.started_at,
            "kind": x.kind,
            "name": x.name,
            "duration_s": x.duration_s,
            "distance_m": x.distance_m,
            "kcal": x.kcal,
            "avg_hr": x.avg_hr,
            "max_hr": x.max_hr,
        }
        for x in found
    ]
    conn.execute(
        sa.delete(a).where(
            sa.or_(
                a.c.day.between(monday, sunday),
                a.c.garmin_activity_id.in_([r["garmin_activity_id"] for r in rows]),
            )
        )
    )
    if rows:
        conn.execute(sa.insert(a), rows)
    conn.execute(sa.delete(w).where(w.c.monday == monday))
    conn.execute(sa.insert(w).values(monday=monday, read_at=now))


def _figures(row: sa.Row[Any]) -> Figures:
    return Figures.model_validate(
        {**row._mapping, "activity_id": row._mapping["garmin_activity_id"]}
    )


def _first(conn: sa.Connection) -> date | None:
    days = [
        conn.execute(sa.select(sa.func.min(table.c.day))).scalar_one()
        for table in (t.training_session, t.run_log)
    ]
    return min((d for d in days if d is not None), default=None)


def past_week(engine: sa.Engine, watch: Watch, day: date, today: date, now: datetime) -> PastWeek:
    """The week of a day. Without Garmin it still says what is stored here."""
    monday = day - timedelta(day.weekday())
    sunday = monday + timedelta(6)
    if monday > today:
        raise DomainError("invalid_argument", "that week has not come")
    with engine.connect() as conn:
        wanted = _wanted(conn, monday, now, today)
    complete = True
    if wanted:
        try:
            found = watch.activities(monday, sunday)
        except DomainError:
            complete = False
        else:
            with engine.begin() as conn:
                _keep(conn, monday, sunday, found, now)
    a, x, r = t.garmin_activity, t.training_session, t.run_log
    days = [monday + timedelta(i) for i in range(7) if monday + timedelta(i) <= today]
    with engine.connect() as conn:
        sessions = conn.execute(
            sa.select(x.c.id, x.c.day, x.c.garmin_activity_id)
            .where(x.c.day.in_(days))
            .order_by(x.c.id)
        ).all()
        ran = conn.execute(sa.select(r).where(r.c.day.in_(days)).order_by(r.c.started_at)).all()
        # A session past midnight is of the day before, and its activity of the day after.
        ids = [s.garmin_activity_id for s in (*sessions, *ran) if s.garmin_activity_id is not None]
        seen = conn.execute(
            sa.select(a)
            .where(sa.or_(a.c.day.in_(days), a.c.garmin_activity_id.in_(ids)))
            .order_by(a.c.started_at)
        ).all()
        by_id = {row.garmin_activity_id: _figures(row) for row in seen}
        known = set(
            conn.execute(
                sa.select(x.c.garmin_activity_id)
                .where(x.c.garmin_activity_id.in_(by_id))
                .union(sa.select(r.c.garmin_activity_id).where(r.c.garmin_activity_id.in_(by_id)))
            ).scalars()
        )
        loose = [(row.day, by_id[row.garmin_activity_id]) for row in seen]
        loose = [(d, f) for d, f in loose if f.activity_id not in known]
        return PastWeek(
            monday=monday,
            days=[
                PastDay(
                    day=d,
                    sessions=[
                        PastSession(
                            done=training.session_done(conn, s.id),
                            figures=by_id.get(s.garmin_activity_id),
                        )
                        for s in sessions
                        if s.day == d
                    ],
                    runs=[
                        PastRun(done=runs.done_out(x), figures=by_id.get(x.garmin_activity_id))
                        for x in ran
                        if x.day == d
                    ],
                    others=[f for at, f in loose if at == d and f.kind != "walk"],
                    walks=[f for at, f in loose if at == d and f.kind == "walk"],
                )
                for d in days
            ],
            first=_first(conn),
            complete=complete,
        )
