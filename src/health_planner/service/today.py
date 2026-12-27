"""What the rules of `domain/today.py` read, out of what is stored (requirement R9.62)."""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from typing import Any

import sqlalchemy as sa
from pydantic import BaseModel, Field

from health_planner.db import schema as t
from health_planner.domain import today as rules
from health_planner.service import runs, training, training_week
from health_planner.service.program import Program

LOOK_BACK = 60
ALIKE = 0.6  # of a session's exercises: a session logged without its name was that one


class Reason(BaseModel):
    why: rules.Why
    session: training_week.Session | None
    days: int | None
    day: date | None


class Suggestion(BaseModel):
    sessions: list[training_week.Session] = Field(description="Empty is rest")
    reasons: list[Reason]
    others: list[training_week.Session] = Field(description="What would do as well")
    tomorrow: list[training_week.Session] | None = Field(
        description="What tomorrow would change to, if the user wants"
    )


class Advice(BaseModel):
    """By how the user feels. Nothing is written: taking it is saving the day."""

    well: Suggestion
    tired: Suggestion
    ill: Suggestion


def _lifted(conn: sa.Connection, program: Program, since: date) -> dict[date, list[str]]:
    """The strength sessions by day. One logged without a name is the type it shares most of its
    exercises with, or none."""
    x, s, p, y = t.training_session, t.logged_set, t.planned_session, t.session_type
    tracks: dict[int, set[int]] = defaultdict(set)
    for r in conn.execute(
        sa.select(s.c.training_session_id, s.c.track_id)
        .join(x, x.c.id == s.c.training_session_id)
        .where(x.c.day >= since, s.c.superseded_by.is_(None))
        .distinct()
    ):
        tracks[r.training_session_id].add(r.track_id)
    known = {
        name: {k.id for k in found if k.id is not None}
        for name, found in training.templates(conn, program)
    }

    def like(done: set[int]) -> str:
        shared, name = max(((len(done & ids), n) for n, ids in known.items()), default=(0, ""))
        return f"strength:{name}" if done and shared >= ALIKE * len(done) else ""

    out: dict[date, list[str]] = defaultdict(list)
    for row in conn.execute(
        sa.select(x.c.id, x.c.day, y.c.name)
        .outerjoin(p, p.c.id == x.c.planned_session_id)
        .outerjoin(y, y.c.id == p.c.session_type_id)
        .where(x.c.day >= since)
        .order_by(x.c.id)
    ):
        out[row.day].append(f"strength:{row.name}" if row.name else like(tracks[row.id]))
    return out


def advice(
    conn: sa.Connection,
    program: Program,
    today: date,
    week: Sequence[training_week.PlannedDay],
    home: Any,
) -> Advice:
    """`home` is the runs of the phone's snapshot, or None without heart-rate settings."""
    since = today - timedelta(LOOK_BACK)
    done = _lifted(conn, program, since)
    r = t.run_log
    for row in conn.execute(sa.select(r.c.day, r.c.kind).where(r.c.day >= since)):
        done[row.day].append(row.kind or "")
    ahead = {p.kind: p for p in home.next} if home is not None else {}
    now = rules.Now(
        today=today,
        done=done,
        plan={d.day: [s.code for s in d.sessions] for d in week},
        usual=[
            c
            for c in training_week.pattern_names(conn)
            if home is not None or c not in training_week.RUNS
        ],
        run_m=home.distance.done_m if home is not None else 0.0,
        limit_m=home.distance.limit_m if home is not None else None,
        next_m=_metres(ahead),
    )
    find = training_week.finder(conn)
    return Advice(
        well=_out(rules.well(now), find),
        tired=_out(rules.tired(now), find),
        ill=_out(rules.ill(now), find),
    )


def _metres(ahead: Mapping[str, runs.RunPlan]) -> dict[str, float]:
    """About how far each goes: a time at the pace of the last one."""
    out = {}
    for kind, p in ahead.items():
        if p.distance_m is not None:
            out[kind] = p.distance_m
        elif p.seconds and p.last is not None and p.last.duration_s:
            out[kind] = p.seconds * p.last.distance_m / p.last.duration_s
    return out


def _out(s: rules.Suggestion, find: training_week.Finder) -> Suggestion:
    def named(codes: Sequence[str]) -> list[training_week.Session]:
        return [x for c in codes if (x := find(c)) is not None]

    return Suggestion(
        sessions=named(s.sessions),
        reasons=[
            Reason(
                why=r.why, session=find(r.session) if r.session else None, days=r.days, day=r.day
            )
            for r in s.reasons
        ],
        others=named(s.others),
        tomorrow=named(s.tomorrow) if s.tomorrow is not None else None,
    )
