"""The runs of the past and the user's running settings, once (requirements R8.35).

The kind of each run comes from a private file of answers, taken from what was prescribed: never
from its pace. The snapshot has no heart rate by second, only the time in each zone of the watch;
the top of zone 2 is the easy cap, so the time above it is known.
"""

from datetime import date
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from pydantic import BaseModel, ConfigDict, TypeAdapter

from health_planner.db import schema as t
from health_planner.domain.errors import DomainError
from health_planner.service import training_week
from health_planner.service.runs import Kind


class _Loose(BaseModel):
    model_config = ConfigDict(extra="ignore")  # both files say more, for whoever reads them


class PastRun(_Loose):
    activityId: int  # noqa: N815 - as Garmin names it
    startTimeLocal: str  # noqa: N815
    distance: float | None = None
    duration: float
    averageHR: float | None = None  # noqa: N815
    maxHR: float | None = None  # noqa: N815
    hrTimeInZone_3: float | None = None  # noqa: N815
    hrTimeInZone_4: float | None = None  # noqa: N815
    hrTimeInZone_5: float | None = None  # noqa: N815


class Answer(_Loose):
    kind: Kind | None
    main_min: float | None = None
    repeats: int = 0
    one_off: bool = False


class Settings(_Loose):
    max_hr_setting: int
    highest_recorded_run: int | None = None
    zone2_top: int


class Answers(_Loose):
    zones: Settings
    runs: dict[str, Answer]
    week: dict[int, list[str]]  # by weekday, from Monday


def read_files(snapshot: Path, answers: Path) -> tuple[list[PastRun], Answers]:
    return (
        TypeAdapter(list[PastRun]).validate_json(snapshot.read_text(encoding="utf-8")),
        Answers.model_validate_json(answers.read_text(encoding="utf-8")),
    )


def apply(conn: sa.Connection, found: list[PastRun], answers: Answers, today: date) -> list[str]:
    """Each activity once; the settings and the pattern as they are now."""
    unknown = [r.activityId for r in found if str(r.activityId) not in answers.runs]
    if unknown:
        raise DomainError("invalid_argument", f"runs without an answer: {unknown}")
    said: list[str] = []
    known = set(conn.execute(sa.select(t.run_log.c.garmin_activity_id)).scalars())
    for r in found:
        a = answers.runs[str(r.activityId)]
        if r.activityId in known:
            continue
        over = sum(x or 0.0 for x in (r.hrTimeInZone_3, r.hrTimeInZone_4, r.hrTimeInZone_5))
        main_s = a.main_min * 60 if a.main_min else r.duration
        conn.execute(
            sa.insert(t.run_log).values(
                day=date.fromisoformat(r.startTimeLocal[:10]),
                started_at=r.startTimeLocal,
                garmin_activity_id=r.activityId,
                kind=a.kind,
                distance_m=r.distance or 0.0,
                duration_s=r.duration,
                main_s=main_s,
                avg_hr=round(r.averageHR) if r.averageHR else None,
                max_hr=round(r.maxHR) if r.maxHR else None,
                under_share=max(1 - over / main_s, 0.0) if r.averageHR else None,
                repeats=a.repeats,
                one_off=a.one_off,
                chart=[],
            )
        )
        said.append(f"{r.startTimeLocal[:10]} {a.kind or 'distance only'}")
    said += _settings(conn, answers.zones, today) + _pattern(conn, answers.week)
    return said


def _settings(conn: sa.Connection, z: Settings, today: date) -> list[str]:
    h = t.heart_rate
    new: dict[str, Any] = {
        "max_hr": z.max_hr_setting,
        "zone_2_top": z.zone2_top,
        "highest_seen": z.highest_recorded_run,
    }
    last = conn.execute(sa.select(h).order_by(h.c.effective_from.desc()).limit(1)).one_or_none()
    if last is not None and all(getattr(last, k) == v for k, v in new.items()):
        return []
    conn.execute(sa.delete(h).where(h.c.effective_from == today))
    conn.execute(sa.insert(h).values(effective_from=today, **new))
    return [f"heart rate: {new}"]


def _pattern(conn: sa.Connection, week: dict[int, list[str]]) -> list[str]:
    p = t.week_pattern
    rows = [(d, n, code) for d, codes in sorted(week.items()) for n, code in enumerate(codes)]
    now = [tuple(r) for r in conn.execute(sa.select(p.c.weekday, p.c.position, p.c.session))]
    if sorted(now) == rows:
        return []
    conn.execute(sa.delete(p))
    for weekday, position, session in rows:
        conn.execute(sa.insert(p).values(weekday=weekday, position=position, session=session))
    shown = training_week.pattern_names(conn)
    if len(shown) != len(rows):
        raise DomainError("invalid_argument", "a session of the week is not in the program")
    return [f"week: {', '.join(shown)}"]
