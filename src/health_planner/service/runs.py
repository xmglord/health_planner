"""Runs: the next one by the rules, to the watch and back (requirements R8.26-R8.35)."""

from collections.abc import Sequence
from datetime import date, datetime, timedelta
from typing import Any, Literal

import sqlalchemy as sa
from pydantic import BaseModel, Field

from health_planner.db import schema as t
from health_planner.domain import run_steps, runs
from health_planner.domain.errors import DomainError
from health_planner.service.garmin import RunActivity, Watch
from health_planner.service.writes import inserted_id

RULES = runs.Rules()
Kind = Literal["easy", "long", "intervals"]


class RunStepOut(BaseModel):
    role: Literal["warmup", "main", "work", "recovery", "cooldown"]
    times: int = Field(description="Over 1 inside the repeats of an interval run")
    seconds: int | None
    metres: float | None
    low: int | None = Field(description="bpm")
    high: int | None


class RunLimits(BaseModel):
    easy_cap: int
    easy_back: int = Field(description="Over the cap, slow down or walk until here")
    recovery_high: int = Field(description="A recovery that does not come back under it ends the "
                               "repeats")  # fmt: skip


class RunDone(BaseModel):
    id: int
    day: date
    kind: Kind | None
    distance_m: float
    duration_s: float
    main_s: float
    avg_hr: int | None
    max_hr: int | None
    under_share: float | None = Field(description="Of the main part, under the easy cap")
    repeats: int
    as_planned: bool | None
    one_off: bool
    chart: list[int]


class RunPlan(BaseModel):
    kind: Kind
    outcome: str
    main_s: int | None
    distance_m: float | None
    repeats: int | None
    steps: list[RunStepOut]
    limits: RunLimits
    seconds: float | None = Field(description="How long it should take in all")
    last: RunDone | None


class PlannedRun(BaseModel):
    id: int
    plan: RunPlan
    on_watch: bool


class RunDay(BaseModel):
    day: date
    planned: PlannedRun | None
    done: list[RunDone]


class RunReading(BaseModel):
    """An activity that was not run from the workout: only the user knows what it was."""

    activity_id: int
    started_at: str
    distance_m: float
    duration_s: float


class RunRead(BaseModel):
    day: RunDay
    asks: list[RunReading]


class RunSaved(BaseModel):
    day: RunDay
    on_watch: bool
    watch_problem: str | None


def limits_on(conn: sa.Connection, day: date) -> runs.Limits:
    h = t.heart_rate
    row = conn.execute(
        sa.select(h).where(h.c.effective_from <= day).order_by(h.c.effective_from.desc()).limit(1)
    ).one_or_none()
    if row is None:
        raise DomainError("not_found", "no heart-rate settings: a run has no limits without them")
    return runs.limits(row.max_hr, row.zone_2_top, row.highest_seen)


def has_limits(conn: sa.Connection) -> bool:
    return conn.execute(sa.select(t.heart_rate.c.id).limit(1)).first() is not None


def _rows(conn: sa.Connection) -> Sequence[sa.Row[Any]]:
    r = t.run_log
    return conn.execute(sa.select(r).order_by(r.c.day, r.c.id)).all()


def _run(row: sa.Row[Any]) -> runs.Run:
    return runs.Run(
        row.day,
        row.kind,
        row.distance_m,
        row.main_s,
        row.under_share,
        row.repeats,
        row.as_planned,
        row.one_off,
    )


def done_out(row: sa.Row[Any]) -> RunDone:
    return RunDone.model_validate({f: getattr(row, f) for f in RunDone.model_fields})


def _easy_speed(history: Sequence[sa.Row[Any]]) -> float | None:
    last = [r for r in history if r.kind == "easy" and r.duration_s and r.distance_m][-3:]
    seconds = sum(r.duration_s for r in last)
    return sum(r.distance_m for r in last) / seconds if seconds else None


def _steps_out(steps: run_steps.Steps) -> list[RunStepOut]:
    out = []
    for s in steps:
        inside = s.steps if isinstance(s, run_steps.RunRepeat) else (s,)
        times = s.times if isinstance(s, run_steps.RunRepeat) else 1
        out += [
            RunStepOut(
                role=x.role, times=times, seconds=x.seconds, metres=x.metres, low=x.low, high=x.high
            )
            for x in inside
        ]
    return out


def _prescribed(
    conn: sa.Connection, kind: Kind, day: date
) -> tuple[runs.Next, run_steps.Steps, runs.Limits]:
    limits = limits_on(conn, day)
    n = runs.next_run(kind, [_run(r) for r in _rows(conn)], day, RULES)
    return n, run_steps.build(n, limits, RULES), limits


def propose(conn: sa.Connection, kind: Kind, day: date) -> RunPlan:
    n, steps, limits = _prescribed(conn, kind, day)
    rows = _rows(conn)
    last = next(
        (r for r in reversed(rows) if r.kind == kind and not r.one_off and r.day < day), None
    )
    return RunPlan(
        kind=kind,
        outcome=n.outcome,
        main_s=n.main_s,
        distance_m=n.distance_m,
        repeats=n.repeats,
        steps=_steps_out(steps),
        limits=RunLimits(
            easy_cap=limits.easy_cap,
            easy_back=limits.easy_back,
            recovery_high=limits.recovery_high,
        ),
        seconds=run_steps.seconds(steps, _easy_speed(rows)),
        last=done_out(last) if last is not None else None,
    )


def _saved(conn: sa.Connection, day: date) -> sa.Row[Any] | None:
    p = t.planned_run
    return conn.execute(
        sa.select(p).where(p.c.day == day, p.c.removed_at.is_(None)).order_by(p.c.id.desc())
    ).first()


def run_day(conn: sa.Connection, day: date) -> RunDay:
    p = _saved(conn, day)
    r = t.run_log
    done = conn.execute(sa.select(r).where(r.c.day == day).order_by(r.c.id)).all()
    if p is not None and any(x.planned_run_id == p.id for x in done):
        p = None  # it was run
    return RunDay(
        day=day,
        planned=PlannedRun(
            id=p.id, plan=RunPlan.model_validate(p.plan), on_watch=p.garmin_workout_id is not None
        )
        if p is not None
        else None,
        done=[done_out(x) for x in done],
    )


def _rebuilt(plan: RunPlan) -> run_steps.Steps:
    """The steps of a stored plan, with its repeats together again."""
    out: list[run_steps.RunStep | run_steps.RunRepeat] = []
    inside: list[run_steps.RunStep] = []
    times = 1
    for s in plan.steps:
        step = run_steps.RunStep(s.role, s.seconds, s.metres, s.low, s.high)
        if s.role in ("work", "recovery"):
            inside.append(step)
            times = s.times
            continue
        if inside:
            out.append(run_steps.RunRepeat(times, tuple(inside)))
            inside = []
        out.append(step)
    if inside:
        out.append(run_steps.RunRepeat(times, tuple(inside)))
    return tuple(out)


def save_and_send(
    engine: sa.Engine, watch: Watch, kind: Kind, day: date, name: str, now: datetime
) -> RunSaved:
    """The run of the day, in place of the one that was waiting. Called again for the same run it
    only sends what is not on the watch. The plan stays when Garmin does not answer."""
    p = t.planned_run
    with engine.begin() as conn:
        plan = propose(conn, kind, day)
        waiting = run_day(conn, day).planned
        old = _saved(conn, day) if waiting is not None else None
        if waiting is not None and old is not None and waiting.plan == plan:
            run_id, workout_id, replaced = old.id, old.garmin_workout_id, None
        else:
            replaced = old.garmin_workout_id if old is not None else None
            if old is not None:
                conn.execute(sa.update(p).where(p.c.id == old.id).values(removed_at=now))
            values = {"day": day, "kind": kind, "outcome": plan.outcome}
            run_id = inserted_id(
                conn.execute(sa.insert(p).values(plan=plan.model_dump(mode="json"), **values))
            )
            workout_id = None
    problem = None
    try:
        if workout_id is None:
            workout_id = watch.send_run(name, _rebuilt(plan), day, plan.seconds)
            with engine.begin() as conn:
                conn.execute(
                    sa.update(p).where(p.c.id == run_id).values(garmin_workout_id=workout_id)
                )
        if replaced is not None:
            watch.delete(replaced)
    except DomainError as e:
        problem = e.message
    with engine.connect() as conn:
        return RunSaved(
            day=run_day(conn, day), on_watch=workout_id is not None, watch_problem=problem
        )


# Back from the watch ------------------------------------------------------------------------------


def _store(
    conn: sa.Connection,
    a: RunActivity,
    day: date,
    kind: Kind | None,
    one_off: bool,
    planned: sa.Row[Any] | None,
) -> None:
    limits = limits_on(conn, day)
    if planned is not None:
        steps = _rebuilt(RunPlan.model_validate(planned.plan))
        judged = run_steps.judge(steps, a.laps, a.beats, limits)
    else:
        judged = run_steps.judge_free(a.duration_s, a.beats, limits)
    conn.execute(
        sa.insert(t.run_log).values(
            day=day,
            started_at=a.started_at,
            garmin_activity_id=a.id,
            planned_run_id=planned.id if planned is not None else None,
            kind=kind,
            distance_m=a.distance_m,
            duration_s=a.duration_s,
            avg_hr=a.avg_hr,
            max_hr=a.max_hr,
            main_s=judged.main_s,
            under_share=judged.under_share,
            repeats=judged.repeats,
            as_planned=judged.as_planned,
            chart=judged.chart,
            one_off=one_off,
        )
    )


def _new(conn: sa.Connection, found: Sequence[RunActivity]) -> list[RunActivity]:
    known = set(conn.execute(sa.select(t.run_log.c.garmin_activity_id)).scalars())
    return [a for a in found if a.id not in known]


def read(engine: sa.Engine, watch: Watch, day: date) -> RunRead:
    """A run made from its workout is stored without asking; of any other, what it was is asked."""
    found = watch.runs(day, day)
    asks = []
    with engine.begin() as conn:
        for a in _new(conn, found):
            planned = _saved(conn, day)
            if planned is not None and planned.garmin_workout_id in a.workout_ids:
                _store(conn, a, day, planned.kind, False, planned)
            else:
                asks.append(
                    RunReading(
                        activity_id=a.id,
                        started_at=a.started_at,
                        distance_m=a.distance_m,
                        duration_s=a.duration_s,
                    )
                )
        return RunRead(day=run_day(conn, day), asks=asks)


def confirm(
    engine: sa.Engine, watch: Watch, day: date, activity_id: int, kind: Kind | None, one_off: bool
) -> RunRead:
    """What the user says a run was. The watch is read again: nothing of it was kept."""
    found = watch.runs(day, day)
    with engine.begin() as conn:
        a = next((x for x in _new(conn, found) if x.id == activity_id), None)
        if a is not None:
            _store(conn, a, day, kind, one_off, None)
        elif activity_id not in {x.id for x in found}:
            raise DomainError("not_found", f"no run {activity_id} on {day}")
        return RunRead(day=run_day(conn, day), asks=[])


# The week -----------------------------------------------------------------------------------------


class WeekDistance(BaseModel):
    done_m: float
    limit_m: float | None = Field(description="30% over last week, or the mean of the last four")


def week_distance(conn: sa.Connection, monday: date) -> WeekDistance:
    history = [_run(r) for r in _rows(conn)]
    done = sum(r.distance_m for r in history if monday <= r.day < monday + timedelta(7))
    return WeekDistance(done_m=done, limit_m=runs.week_limit(history, monday))
