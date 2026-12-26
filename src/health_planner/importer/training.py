"""The strength history, from a snapshot of the watch's activities (requirements §8.7).

Names come from the program when only one exercise has them, or from a private file of answers;
whatever neither settles is a question in the report, never a guess (R8.18, R8.22). Every
activity is kept as it came, also the ones no exercise of the program matches.
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from pydantic import BaseModel, ConfigDict

from health_planner.db import schema as t
from health_planner.domain import loads
from health_planner.domain.errors import DomainError
from health_planner.service import training
from health_planner.service.garmin import GRAMS
from health_planner.service.program import Program, Track, Variation, read_program
from health_planner.service.writes import inserted_id


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# One exercise for every set of a label, or one per set, over and over: a drop set's segments
# share a label. Empty: it is not an exercise of the program, so it stays in the snapshot only.
Names = str | list[str]


class NameAnswer(_Strict):
    label: str
    exercise: Names
    since: date | None = None  # before it, the label meant another variation


class ActivityAnswer(_Strict):
    one_off: str | None = None  # why it counts neither for nor against progress
    max_test: bool = False
    names: dict[str, Names] = {}
    values: dict[str, list[float]] = {}  # what was done, where the watch says otherwise
    loads: dict[str, dict[str, list[str]]] = {}  # that day, whatever the watch weighed
    note: str | None = None


class Answers(_Strict):
    names: list[NameAnswer] = []
    loads: dict[str, dict[str, dict[str, list[str]]]] = {}  # exercise, watch kg, its parts
    activities: dict[str, ActivityAnswer] = {}


@dataclass(frozen=True)
class SetPlan:
    index: int
    track: Track
    variation: Variation
    number: int
    side: str | None
    value: float
    load: loads.Load


@dataclass
class SessionPlan:
    activity: dict[str, Any]
    day: date
    answer: ActivityAnswer
    sets: list[SetPlan] = field(default_factory=list)
    kept_only: dict[str, int] = field(default_factory=dict)
    questions: list[str] = field(default_factory=list)


@dataclass
class HistoryPlan:
    program: Program
    sessions: list[SessionPlan]

    @property
    def questions(self) -> int:
        return sum(len(s.questions) for s in self.sessions)


def read_files(snapshot: Path, answers: Path) -> tuple[list[dict[str, Any]], Answers]:
    activities = json.loads(snapshot.read_text(encoding="utf-8"))
    return activities, Answers.model_validate_json(answers.read_text(encoding="utf-8"))


def _label(given: dict[str, Any]) -> str:
    guesses = given.get("exercises") or [{}]
    best = max(guesses, key=lambda e: e.get("probability") or 0)
    return f"{best.get('category')}/{best.get('name')}"


def _program_names(conn: sa.Connection) -> dict[str, str]:
    """The labels only one exercise of the program can have."""
    e = t.exercise
    out: dict[str, set[str]] = {}
    for r in conn.execute(
        sa.select(e.c.name, e.c.garmin_category, e.c.garmin_name, e.c.garmin_weighted_name).where(
            e.c.retired_at.is_(None)
        )
    ):
        for name in {r.garmin_name, r.garmin_weighted_name or r.garmin_name}:
            out.setdefault(f"{r.garmin_category}/{name}", set()).add(r.name)
    return {label: next(iter(names)) for label, names in out.items() if len(names) == 1}


def plan(
    conn: sa.Connection, activities: Sequence[dict[str, Any]], answers: Answers
) -> HistoryPlan:
    program = read_program(conn, date.max)
    alone = _program_names(conn)
    known = {str(a["id"]) for a in activities}
    if strangers := sorted(set(answers.activities) - known):
        raise DomainError("invalid_argument", f"the snapshot has no activity {strangers[0]}")
    sessions = [
        _session(program, alone, a, answers)
        for a in sorted(activities, key=lambda a: str(a["started_at"]))
    ]
    return HistoryPlan(program, sessions)


def _exercise_of(
    label: str, nth: int, day: date, answer: ActivityAnswer, answers: Answers, alone: dict[str, str]
) -> str | None:
    """The exercise of the nth set with a label; empty when it is none, None when nobody said."""
    given: Names | None = answer.names.get(label)
    if given is None:
        rules = [n for n in answers.names if n.label == label]
        if rules:
            valid = [n for n in rules if n.since is None or n.since <= day]
            given = max(valid, key=lambda n: n.since or date.min).exercise if valid else ""
        else:
            given = alone.get(label)
    if isinstance(given, list):
        return given[nth % len(given)]
    return given


def _session(
    program: Program, alone: dict[str, str], activity: dict[str, Any], answers: Answers
) -> SessionPlan:
    key = str(activity["id"])
    day = date.fromisoformat(str(activity["started_at"])[:10])
    answer = answers.activities.get(key, ActivityAnswer())
    s = SessionPlan(activity, day, answer)
    by_name = {v.name: v for v in program.exercises.values()}
    seen: dict[str, int] = {}
    done: dict[str, int] = {}
    active = [x for x in activity["sets"].get("exerciseSets") or [] if x.get("setType") == "ACTIVE"]
    for index, x in enumerate(active, start=1):
        label = _label(x)
        nth = seen[label] = seen.get(label, -1) + 1
        name = _exercise_of(label, nth, day, answer, answers, alone)
        if name is None:
            s.questions.append(f"set {index}: which exercise is {label}?")
            continue
        if not name:
            s.kept_only[label] = s.kept_only.get(label, 0) + 1
            continue
        if name not in by_name:
            raise DomainError("invalid_argument", f"{name!r} is not an exercise of the program")
        v = by_name[name]
        order = done.get(name, 0)
        done[name] = order + 1
        said = answer.values.get(name)
        value: float | None
        if said is not None:
            value = said[order] if order < len(said) else None
        elif v.domain.measure == "seconds":
            value = round(x["duration"]) if x.get("duration") else None
        else:
            value = x.get("repetitionCount")
        if not value:
            s.questions.append(f"set {index}: how much {name} was done?")
            continue
        kg = loads.watch_kg(max(0.0, x.get("weight") or 0.0) / GRAMS)
        load = answer.loads.get(name) or _load(v, kg, answers)
        if load is None:
            s.questions.append(f"set {index}: which load of {name} weighs {kg:g} kg?")
            continue
        sides = len(v.sides)
        s.sets.append(
            SetPlan(
                index,
                program.find(name),
                v,
                order // sides + 1,
                v.sides[order % sides],
                value,
                load,
            )
        )
    for name, said in answer.values.items():
        if done.get(name, 0) != len(said):
            s.questions.append(f"{len(said)} values for {done.get(name, 0)} sets of {name}")
    for name, n in done.items():
        if n % len(by_name[name].sides):
            s.questions.append(f"{name} has {n} sets: which side is missing?")
    return s


def _load(v: Variation, kg: float, answers: Answers) -> loads.Load | None:
    said = answers.loads.get(v.name, {}).get(f"{kg:g}")
    if said is not None:
        if abs(loads.watch_kg(v.domain.kg(said)) - kg) > loads.EPSILON:
            raise DomainError("invalid_argument", f"{v.name}: {said} does not show as {kg:g} kg")
        return said
    options = training.load_options(v, kg)
    return options[0] if len(options) == 1 else None


# Writing ------------------------------------------------------------------------------------------


def _set_types(conn: sa.Connection) -> dict[int, str]:
    m = t.session_template_item
    return {
        r.track_id: r.set_type
        for r in conn.execute(sa.select(m.c.track_id, m.c.set_type).where(m.c.removed_at.is_(None)))
    }


def apply(conn: sa.Connection, p: HistoryPlan, now: datetime) -> tuple[int, int]:
    """Store what is not stored yet: sessions and sets written."""
    if p.questions:
        raise DomainError("invalid_argument", f"{p.questions} questions are still open")
    x, g = t.training_session, t.garmin_snapshot
    stored = set(conn.execute(sa.select(x.c.garmin_activity_id)).scalars())
    kept = set(conn.execute(sa.select(g.c.garmin_activity_id)).scalars())
    types = _set_types(conn)
    sessions = sets = 0
    for s in p.sessions:
        activity_id = int(s.activity["id"])
        if activity_id not in kept:
            conn.execute(
                sa.insert(g).values(
                    garmin_activity_id=activity_id,
                    read_at=now,
                    workout_ids=s.activity.get("workout_ids") or [],
                    payload={"started_at": s.activity["started_at"], "sets": s.activity["sets"]},
                )
            )
        if activity_id in stored or not s.sets:
            continue
        training.refuse_repeated(conn, s.day, [d.track for d in s.sets])
        session_id = inserted_id(
            conn.execute(
                sa.insert(x).values(
                    day=s.day,
                    kind="strength",
                    source="garmin",
                    garmin_activity_id=activity_id,
                    logged_at=now,
                    note=s.answer.note or s.answer.one_off,
                )
            )
        )
        sessions += 1
        positions: dict[str, int] = {}
        tracks: dict[str, int] = {}
        for d in s.sets:
            name = d.track.name
            if name not in tracks:
                tracks[name] = training.track_id(conn, d.track)
            conn.execute(
                sa.insert(t.logged_set).values(
                    training_session_id=session_id,
                    position=positions.setdefault(name, len(positions) + 1),
                    track_id=tracks[name],
                    exercise_id=d.variation.id,
                    set_type="max_test"
                    if s.answer.max_test
                    else types.get(tracks[name], "working"),
                    kind="override" if s.answer.one_off else "regular",
                    round=d.number,
                    side=d.side,
                    **{d.variation.domain.measure: d.value},
                    load={k: list(v) for k, v in d.load.items()},
                    origin="watch_confirmed",
                    garmin_set_index=d.index,
                )
            )
            sets += 1
    return sessions, sets


# The report ---------------------------------------------------------------------------------------


def report(conn: sa.Connection, p: HistoryPlan, day: date) -> str:
    """What would be written, for the user to read, and what the rules then ask for on a day.
    Read it inside the transaction of `apply`, or without the second part."""
    out = ["# Strength history", ""]
    for s in p.sessions:
        why = f" (one-off: {s.answer.one_off})" if s.answer.one_off else ""
        why += " (maximum test)" if s.answer.max_test else ""
        out += [f"## {s.day}{why}", ""]
        out += [f"- **question** {q}" for q in s.questions]
        lines: dict[str, list[SetPlan]] = {}
        for d in s.sets:
            lines.setdefault(d.variation.name, []).append(d)
        for name, group in lines.items():
            unit = " s" if group[0].variation.domain.measure == "seconds" else ""
            sets = ", ".join(
                f"{d.value:g}{unit}" + (f" {d.side[0].upper()}" if d.side else "") for d in group
            )
            used = list(dict.fromkeys(training.load_text(d.load) or "no load" for d in group))
            out.append(f"- {name}: {sets}; {' / '.join(used)}")
        if s.kept_only:
            what = ", ".join(f"{label} ×{n}" for label, n in s.kept_only.items())
            out.append(f"- not in the program, kept as it came: {what}")
        out.append("")
    if not p.questions:
        out += [f"## What comes next, from {day}", ""]
        for track, n in training.next_of_every_track(conn, day):
            flags = f" [{', '.join(n.flags)}]" if n.flags else ""
            targets = "/".join(f"{x:g}" for x in n.targets)
            out.append(
                f"- {track}: {n.outcome}{flags}: {targets}, "
                f"{training.load_text(n.load) or 'no load'} ({n.load_kg:.1f} kg)"
            )
    return "\n".join(out) + "\n"
