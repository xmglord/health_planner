"""How strength and running move over eight weeks (requirements R9.56-R9.58). Rules over what is
stored; no model takes part."""

from collections import defaultdict
from collections.abc import Sequence
from datetime import date, timedelta
from itertools import groupby

import sqlalchemy as sa
from pydantic import BaseModel, Field

from health_planner.db import schema as t
from health_planner.domain import gains
from health_planner.domain.loads import Load
from health_planner.service import weight_trend
from health_planner.service.program import Program

WEEKS = 8
RECENT_DAYS = 28


class ExerciseSession(BaseModel):
    day: date
    values: list[float] = Field(description="Repetitions or seconds; the weaker side of each set")
    load: Load
    load_kg: float
    rir: list[float | None]
    index: float | None = Field(description="Against the first ones of the period, which are 100")


class ExerciseProgress(BaseModel):
    exercise: str
    measure: str
    change: float | None = Field(description="A share; null with fewer than four sessions")
    sessions: list[ExerciseSession] = Field(description="Oldest first")


class GroupSets(BaseModel):
    name: str
    per_week: float


class WeekIndex(BaseModel):
    until: date
    index: float


class StrengthProgress(BaseModel):
    exercises: list[ExerciseProgress]
    change: float | None = Field(description="The mean of the exercises that have one")
    weeks: list[WeekIndex]
    sets: list[GroupSets] = Field(description="Of the last four weeks, by session type")
    per_week: float = Field(description="Sessions, over the last four weeks")


class EasyPace(BaseModel):
    day: date
    pace_s: float = Field(description="Seconds a kilometre, as it was run")
    avg_hr: int
    level_s: float = Field(description="The same at the heart rate of `at_hr`")


class WeekMetres(BaseModel):
    monday: date
    metres: float


class RunProgress(BaseModel):
    at_hr: int | None
    easy: list[EasyPace]
    change: float | None = Field(description="Of the pace at `at_hr`; less than zero is faster")
    weeks: list[WeekMetres]
    longest_m: float | None = Field(description="Of the last 30 days")
    under_share: float | None = Field(description="Of the easy time, under the cap")
    repeats: list[int] = Field(description="Of each interval run, oldest first")
    per_week: float


class Progress(BaseModel):
    since: date
    strength: StrengthProgress
    runs: RunProgress


def _strength(conn: sa.Connection, program: Program, since: date, today: date) -> StrengthProgress:
    s, x = t.logged_set, t.training_session
    rows = conn.execute(
        sa.select(s, x.c.day)
        .join(x, x.c.id == s.c.training_session_id)
        .where(
            x.c.day >= since,
            x.c.day <= today,
            s.c.superseded_by.is_(None),
            s.c.set_type.in_(("working", "drop")),
        )
        .order_by(s.c.track_id, x.c.day, x.c.id, s.c.round, s.c.id)
    ).all()
    body_kg = weight_trend.get_weight_trend(conn, today, today, 7).smoothed.weight_kg
    exercises = []
    for _, group in groupby(rows, key=lambda r: r.track_id):
        # Less on purpose is not a loss, and another variation is another exercise.
        sets = [r for r in group if r.kind != "override"]
        sets = [r for r in sets if r.exercise_id == sets[-1].exercise_id]
        if sets:
            exercises.append(_exercise(program, sets, body_kg))
    changes = [e.change for e in exercises if e.change is not None]
    recent = [r for r in rows if r.day > today - timedelta(RECENT_DAYS)]
    return StrengthProgress(
        exercises=sorted(exercises, key=lambda e: (e.change is None, -(e.change or 0), e.exercise)),
        change=sum(changes) / len(changes) if changes else None,
        weeks=_index(exercises, since, today),
        sets=_by_type(conn, recent),
        per_week=len({r.training_session_id for r in recent}) * 7 / RECENT_DAYS,
    )


def _exercise(
    program: Program, sets: Sequence[sa.Row[tuple[object, ...]]], body_kg: float | None
) -> ExerciseProgress:
    v = program.exercises[sets[0].exercise_id]
    sessions, scores = [], []
    for _, group in groupby(sets, key=lambda r: r.training_session_id):
        done = list(group)
        load = max((r.load for r in done), key=v.domain.kg)
        kg = v.domain.kg(load)
        # Sets left lighter than the session's are a drop in load, not in repetitions.
        rounds: dict[int, list[sa.Row[tuple[object, ...]]]] = defaultdict(list)
        for r in done:
            if v.domain.kg(r.load) >= kg - 0.01:
                rounds[r.round].append(r)
        values = [min(r.reps if r.reps is not None else r.seconds for r in x)
                  for x in rounds.values()]  # fmt: skip
        rir = [min((r.rir for r in x if r.rir is not None), default=None) for x in rounds.values()]
        sessions.append(ExerciseSession(day=done[0].day, values=values, load=load,
                                        load_kg=round(kg, 2), rir=rir, index=None))  # fmt: skip
        scores.append(
            gains.score(v.domain.measure, values, kg, v.domain.bodyweight, body_kg) or 0.0
        )
    known = scores if all(scores) else []
    if first := gains.base(known):
        for one, at in zip(sessions, known, strict=True):
            one.index = round(100 * at / first, 1)
    return ExerciseProgress(
        exercise=v.name, measure=v.domain.measure, change=gains.change(known), sessions=sessions
    )


def _index(exercises: Sequence[ExerciseProgress], since: date, today: date) -> list[WeekIndex]:
    """The mean of the exercises that can be compared, at the end of each week."""
    out = []
    for n in range(1, WEEKS + 1):
        until = min(since + timedelta(7 * n - 1), today)
        level = []
        for e in exercises:
            past = [s.index for s in e.sessions if s.index is not None and s.day <= until]
            if len(past) >= gains.SIDE:
                level.append(sum(past[-gains.SIDE :]) / gains.SIDE)
        if level:
            out.append(WeekIndex(until=until, index=round(sum(level) / len(level), 1)))
    return out


def _by_type(conn: sa.Connection, rows: Sequence[sa.Row[tuple[object, ...]]]) -> list[GroupSets]:
    """An exercise of two session types counts in the first."""
    m, y = t.session_template_item, t.session_type
    of: dict[int, str] = {}
    for item in conn.execute(
        sa.select(m.c.track_id, y.c.name)
        .join(y, y.c.id == m.c.session_type_id)
        .where(m.c.removed_at.is_(None), y.c.retired_at.is_(None))
        .order_by(y.c.id)
    ):
        of.setdefault(item.track_id, item.name)
    counted: dict[str, set[tuple[int, int, int]]] = {name: set() for name in of.values()}
    for r in rows:
        if r.track_id in of:
            counted[of[r.track_id]].add((r.training_session_id, r.track_id, r.round))
    return [
        GroupSets(name=k, per_week=round(len(v) * 7 / RECENT_DAYS, 1)) for k, v in counted.items()
    ]


def _runs(conn: sa.Connection, since: date, today: date) -> RunProgress:
    r = t.run_log
    rows = conn.execute(
        sa.select(r).where(r.c.day >= since, r.c.day <= today).order_by(r.c.day, r.c.id)
    ).all()
    easy = [x for x in rows if x.kind == "easy" and x.avg_hr and x.distance_m > 0]
    at_hr = round(sum(x.avg_hr for x in easy) / len(easy)) if easy else None
    paces = []
    for x in easy:
        pace = x.duration_s / (x.distance_m / 1000)
        level = gains.same_effort_pace(pace, x.avg_hr, at_hr or x.avg_hr)
        paces.append(
            EasyPace(day=x.day, pace_s=round(pace), avg_hr=x.avg_hr, level_s=round(level, 1))
        )
    metres = {since + timedelta(7 * n): 0.0 for n in range(WEEKS)}
    for x in rows:
        metres[x.day - timedelta((x.day - since).days % 7)] += x.distance_m
    judged = [x for x in rows if x.kind in ("easy", "long") and x.under_share is not None]
    main = sum(x.main_s for x in judged)
    recent = [x for x in rows if x.day > today - timedelta(RECENT_DAYS)]
    month = [x.distance_m for x in rows if x.day > today - timedelta(30)]
    return RunProgress(
        at_hr=at_hr,
        easy=paces,
        change=gains.change([p.level_s for p in paces]),
        weeks=[WeekMetres(monday=k, metres=v) for k, v in metres.items()],
        longest_m=max(month, default=None),
        under_share=sum(x.main_s * x.under_share for x in judged) / main if main else None,
        repeats=[x.repeats for x in rows if x.kind == "intervals"],
        per_week=len(recent) * 7 / RECENT_DAYS,
    )


def progress(conn: sa.Connection, program: Program, today: date) -> Progress:
    """This week and the seven before it."""
    monday = today - timedelta(today.weekday())
    since = monday - timedelta(7 * (WEEKS - 1))
    return Progress(
        since=since,
        strength=_strength(conn, program, since, today),
        runs=_runs(conn, since, today),
    )
