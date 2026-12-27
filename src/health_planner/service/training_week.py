"""Which session goes on which day (requirements R8.32). Loads, minutes and distances are not here:
they are computed on the day, from what was done until then.
"""

from collections.abc import Callable, Sequence
from datetime import date, datetime
from typing import Literal

import sqlalchemy as sa
from pydantic import BaseModel, Field

from health_planner.api import models
from health_planner.db import schema as t
from health_planner.domain.errors import DomainError
from health_planner.service import body

RUNS = ("easy", "long", "intervals")


class Session(BaseModel):
    code: str = Field(description="easy, long, intervals, strength:<type> or light:<type>")
    kind: Literal["run", "strength", "light"]
    name: str | None = Field(description="Of the strength session; null for a run")


class PlannedDay(BaseModel):
    day: date
    sessions: list[Session]
    saved: bool = Field(description="False: it is what usually goes on that weekday")


def _types(conn: sa.Connection) -> dict[str, str]:
    y = t.session_type
    names = conn.execute(sa.select(y.c.name).where(y.c.retired_at.is_(None))).scalars()
    return {n.casefold(): n for n in names}


def _session(code: str, types: dict[str, str]) -> Session | None:
    """None when its strength session is no longer in the program."""
    if code in RUNS:
        return Session(code=code, kind="run", name=None)
    kind, _, name = code.partition(":")
    known = types.get(name.casefold())
    if known is None or kind not in ("strength", "light"):
        return None
    return Session(
        code=f"{kind}:{known}", kind="light" if kind == "light" else "strength", name=known
    )


def _pattern(conn: sa.Connection) -> dict[int, list[str]]:
    p = t.week_pattern
    out: dict[int, list[str]] = {}
    for r in conn.execute(sa.select(p).order_by(p.c.weekday, p.c.position)):
        out.setdefault(r.weekday, []).append(r.session)
    if out:
        return out
    y = t.session_type
    for r in conn.execute(sa.select(y).where(y.c.retired_at.is_(None)).order_by(y.c.id)):
        for weekday in r.weekdays:
            out.setdefault(weekday, []).append(f"strength:{r.name}")
    return out


def pattern_names(conn: sa.Connection) -> list[str]:
    """The usual week as stored, without what the program no longer has."""
    types = _types(conn)
    return [
        s.code
        for _, codes in sorted(_pattern(conn).items())
        for c in codes
        if (s := _session(c, types)) is not None
    ]


type Finder = Callable[[str], Session | None]


def finder(conn: sa.Connection) -> Finder:
    types = _types(conn)
    return lambda code: _session(code, types)


def usual_week(conn: sa.Connection) -> list[list[Session]]:
    """Monday first. It is what a day has until it is changed."""
    types, pattern = _types(conn), _pattern(conn)
    return [[s for c in pattern.get(i, []) if (s := _session(c, types))] for i in range(7)]


def save_usual(conn: sa.Connection, days: Sequence[Sequence[str]]) -> None:
    """Days already saved keep what they have."""
    types = _types(conn)
    known = [[_session(c, types) for c in codes] for codes in days]
    if any(None in x for x in known) or any(len(set(codes)) != len(codes) for codes in days):
        raise DomainError("invalid_argument", "a session of that week is not in the program")
    if not any(known):
        raise DomainError("invalid_argument", "a week without sessions")
    p = t.week_pattern
    conn.execute(sa.delete(p))
    conn.execute(
        sa.insert(p),
        [
            {"weekday": weekday, "position": n, "session": s.code}
            for weekday, sessions in enumerate(known)
            for n, s in enumerate(sessions)
            if s is not None
        ],
    )


def planned_days(conn: sa.Connection, days: Sequence[date]) -> list[PlannedDay]:
    types, pattern = _types(conn), _pattern(conn)
    d = t.week_day
    saved = {r.day: r.sessions for r in conn.execute(sa.select(d).where(d.c.day.in_(days)))}
    return [
        PlannedDay(
            day=day,
            sessions=[
                s
                for c in saved.get(day, pattern.get(day.weekday(), []))
                if (s := _session(c, types))
            ],
            saved=day in saved,
        )
        for day in days
    ]


def day_type(sessions: Sequence[Session]) -> models.DayTypeName:
    """What the diet calls a day with these sessions."""
    lifts = any(s.kind != "run" for s in sessions)
    ran = any(s.kind == "run" for s in sessions)
    if lifts and ran:
        return "strength_cardio"
    return "strength" if lifts else "cardio" if ran else "rest"


def _take_out(conn: sa.Connection, day: date, stay: Sequence[Session], now: datetime) -> None:
    """What was waiting for that day and is no longer in it. Its workouts are deleted from Garmin
    afterwards, outside the transaction. A session the week never had, asked for on its own, goes
    only when the day becomes rest."""
    before = planned_days(conn, [day])[0].sessions
    names = {s.name for s in stay if s.kind != "run"}
    kinds = {s.code for s in stay if s.kind == "run"}
    s, y, p, r = t.planned_session, t.session_type, t.planned_run, t.run_log
    waiting = sa.select(s.c.id).join(y, y.c.id == s.c.session_type_id)
    lifts: list[sa.ColumnElement[bool]] = [
        s.c.day == day,
        s.c.status == "saved",
        s.c.removed_at.is_(None),
    ]
    done = sa.select(r.c.planned_run_id).where(r.c.planned_run_id.is_not(None))
    ran: list[sa.ColumnElement[bool]] = [
        p.c.day == day,
        p.c.removed_at.is_(None),
        p.c.id.not_in(done),
    ]
    if stay:
        lifts.append(y.c.name.in_({x.name for x in before if x.kind != "run"} - names))
        ran.append(p.c.kind.in_({x.code for x in before if x.kind == "run"} - kinds))
    gone = conn.execute(waiting.where(*lifts)).scalars().all()
    conn.execute(sa.update(s).where(s.c.id.in_(gone)).values(removed_at=now))
    conn.execute(sa.update(p).where(*ran).values(removed_at=now))


def save_day(
    conn: sa.Connection, day: date, codes: Sequence[str], today: date, now: datetime
) -> None:
    """The type of the day follows its sessions, and its targets follow the type."""
    if day < today:
        raise DomainError("invalid_argument", "a day that passed is not planned")
    types = _types(conn)
    sessions = [_session(c, types) for c in codes]
    if len(set(codes)) != len(codes) or None in sessions:
        raise DomainError("invalid_argument", "a session of that day is not in the program")
    known = [s for s in sessions if s is not None]
    _take_out(conn, day, known, now)
    d = t.week_day
    conn.execute(sa.delete(d).where(d.c.day == day))
    conn.execute(sa.insert(d).values(day=day, sessions=[s.code for s in known], saved_at=now))
    body.update_day(conn, day, day_type(known), None, None, False, None, now)
