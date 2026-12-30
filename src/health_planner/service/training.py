"""Strength sessions: proposed by the rules, accepted by the user, logged (requirements §8).

The numbers of a session come from domain/progression.py, or from an override the user stated
(T1). A proposal is kept until it is saved, so what is stored is what the rules gave (R8.19).
"""

from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from itertools import groupby
from typing import Any

import sqlalchemy as sa

from health_planner.api import training as api
from health_planner.db import schema as t
from health_planner.domain import loads, progression
from health_planner.domain.errors import DomainError
from health_planner.domain.progression import DoneSet, Exposure, History, Prescription
from health_planner.service import training_week, weight_trend
from health_planner.service.program import Program, Track, Variation, read_program
from health_planner.service.writes import inserted_id

LIGHT_SETS = 2
PROPOSAL_DAYS = 30
COUNTED = ("working", "drop", "skill")  # a warm-up or a maximum test is not progress


@dataclass(frozen=True)
class _Item:
    """A line of the template, or one the user asked for on the day."""

    position: int
    segment: int | None
    track: Track
    set_type: api.SetType
    station: str | None = None
    transition_note: str | None = None
    note: str | None = None


# History ------------------------------------------------------------------------------------------


def _exposures(conn: sa.Connection, program: Program, track: Track, day: date) -> list[Exposure]:
    """The past sessions of a track. Sets that differ from the session's load say so."""
    if track.id is None:
        return []
    s, x, p = t.logged_set, t.training_session, t.prescribed_set
    rows = conn.execute(
        sa.select(
            s,
            x.c.day,
            p.c.load.label("planned_load"),
            p.c.target,
        )
        .join(x, x.c.id == s.c.training_session_id)
        .outerjoin(p, p.c.id == s.c.prescribed_set_id)
        .where(
            s.c.track_id == track.id,
            s.c.superseded_by.is_(None),
            s.c.set_type.in_(COUNTED),
            x.c.day <= day,
        )
        .order_by(x.c.day, x.c.id, s.c.round, s.c.id)
    ).all()
    on_ladder = {v.id for v in track.ladder}
    out = []
    for _, group in groupby(rows, key=lambda r: r.training_session_id):
        sets = [r for r in group if r.exercise_id in on_ladder]
        if not sets:
            continue
        v = program.exercises[sets[0].exercise_id]
        planned = next((r.planned_load for r in sets if r.planned_load is not None), None)
        load = planned if planned is not None else max((r.load for r in sets), key=v.domain.kg)
        targets: dict[int, float] = {}
        for r in sets:
            if r.target is not None:
                targets[r.round] = r.target
        out.append(
            Exposure(
                day=sets[0].day,
                exercise=v.domain,
                kind=sets[0].kind,
                load=load,
                sets=tuple(
                    DoneSet(
                        r.round,
                        r.reps if r.reps is not None else r.seconds,
                        r.load if r.load != load else None,
                    )
                    for r in sets
                ),
                targets=tuple(targets[n] for n in sorted(targets)),
            )
        )
    return out


def _held(conn: sa.Connection) -> set[int]:
    h = t.progression_hold
    return set(conn.execute(sa.select(h.c.track_id).where(h.c.released_on.is_(None))).scalars())


def _body_kg(conn: sa.Connection, day: date) -> float | None:
    return weight_trend.get_weight_trend(conn, day, day, 7).smoothed.weight_kg


class _Rules:
    """The rules bound to what is stored, for one day."""

    def __init__(self, conn: sa.Connection, day: date, until: date | None = None) -> None:
        self.conn, self.day = conn, day
        self.until = until or day  # the last session read
        self.program = read_program(conn, day)
        self.held = _held(conn)
        self.body_kg = _body_kg(conn, day)

    def history(self, track: Track, held: bool | None = None) -> History:
        exposures = tuple(_exposures(self.conn, self.program, track, self.until))
        base = [x for x in exposures if x.kind in ("regular", "hold")]
        current = self.program.variation(base[-1].exercise.key) if base else track.start
        return History(
            rule=track.rule,
            ladder=tuple(v.domain for v in track.ladder),
            params=current.params,
            exposures=exposures,
            held=track.id in self.held if held is None else held,
            start=(track.start.domain, track.start_load),
            body_kg=self.body_kg,
        )


# Proposing ----------------------------------------------------------------------------------------


def _session_type(conn: sa.Connection, name: str | None, day: date) -> Any:
    types = _session_types(conn)
    if name is None:
        found = _suggested(types, day)
    else:
        found = next((y for y in types if y.name.casefold() == name.strip().casefold()), None)
    if found is None:
        names = ", ".join(y.name for y in types)
        raise DomainError("not_found", f"say which session; there are: {names or 'none yet'}")
    return found


def _session_types(conn: sa.Connection) -> Sequence[Any]:
    y = t.session_type
    return conn.execute(sa.select(y).where(y.c.retired_at.is_(None)).order_by(y.c.id)).all()


def _suggested(types: Iterable[Any], day: date) -> Any:
    return next((y for y in types if day.weekday() in y.weekdays), None)


def _template(conn: sa.Connection, program: Program, session_type_id: int) -> list[_Item]:
    m = t.session_template_item
    return [
        _Item(
            r.position,
            r.segment,
            program.tracks[r.track_id],
            r.set_type,
            r.station,
            r.transition_note,
            r.note,
        )
        for r in conn.execute(
            sa.select(m)
            .where(m.c.session_type_id == session_type_id, m.c.removed_at.is_(None))
            .order_by(m.c.position, m.c.segment, m.c.id)
        )
    ]


def templates(conn: sa.Connection, program: Program) -> list[tuple[str, list[Track]]]:
    """The strength sessions of the program and what progresses in each."""
    return [
        (y.name, [i.track for i in _template(conn, program, y.id)]) for y in _session_types(conn)
    ]


ALIKE = 0.6  # of what was done, that is in the type
WHOLE = 0.5  # of the type, that was done: two exercises of a session are not that session


def type_by_exercises(
    known: Sequence[tuple[str, Sequence[Track]]], done: Collection[int]
) -> str | None:
    """The type of a session stored without its plan: the only one that most of it belongs to, and
    that was done at least by half. None when there is no such one, or two (R9.64)."""
    did = set(done)
    alike = [
        (len(ids & did), name)
        for name, tracks in known
        if (ids := {k.id for k in tracks if k.id is not None})
        and len(ids & did) >= max(ALIKE * len(did), WHOLE * len(ids))
    ]
    best = max((n for n, _ in alike), default=0)
    names = [name for n, name in alike if n == best]
    return names[0] if len(names) == 1 else None


def _same(a: Track, b: Track) -> bool:
    return a.name.casefold() == b.name.casefold()


def session_lines(conn: sa.Connection, request: api.Request, day: date) -> list[api.Line]:
    """The session as the rules give it on a day, with the user's changes."""
    rules = _Rules(conn, day)
    session_type = _session_type(conn, request.session_type, day)
    items = _template(conn, rules.program, session_type.id)
    reasons: dict[str, str] = {}
    held: dict[str, bool] = {}
    overrides: dict[str, api.Change] = {}
    for c in request.changes:
        track = _in_session(rules, items, c.exercise) if c.action != "add" else None
        if c.action == "add":
            added = rules.program.find(c.exercise)
            if any(_same(i.track, added) for i in items):
                raise DomainError("invalid_argument", f"{added.name} is already in the session")
            last = max((i.position for i in items), default=0)
            items.append(_Item(last + 1, None, added, "working"))
            reasons[added.name] = c.reason
        elif track is None:
            raise DomainError("not_found", f"{c.exercise!r} is not in this session")
        elif c.action == "drop":
            items = [i for i in items if not _same(i.track, track)]
        elif c.action == "replace":
            if c.replacement is None:
                raise DomainError("invalid_argument", "replace needs its replacement")
            other = rules.program.find(c.replacement)
            if any(_same(i.track, other) for i in items):
                raise DomainError("invalid_argument", f"{other.name} is already in the session")
            items = [replace(i, track=other) if _same(i.track, track) else i for i in items]
            reasons[other.name] = c.reason
        elif c.action == "override":
            if c.targets is None and c.load is None:
                raise DomainError("invalid_argument", "override needs its targets or its load")
            overrides[track.name] = c
            reasons[track.name] = c.reason
        else:
            held[track.name] = c.action == "hold"
    lines: list[api.Line] = []
    for _, group in groupby(items, key=lambda i: i.position):
        lines += _lines(rules, list(group), request, held, overrides, reasons)
    return lines


def _in_session(rules: _Rules, items: list[_Item], name: str) -> Track | None:
    """A line by its track's name, or by the exercise it is on today."""
    wanted = name.strip().casefold()
    for i in items:
        if i.track.name.casefold() == wanted:
            return i.track
    for i in items:
        exercise = progression.next_prescription(rules.history(i.track), rules.day).exercise
        names = {i.track.start.name.casefold(), rules.program.variation(exercise.key).name}
        if wanted in {n.casefold() for n in names}:
            return i.track
    return None


def _lines(
    rules: _Rules,
    items: list[_Item],
    request: api.Request,
    held: dict[str, bool],
    overrides: dict[str, api.Change],
    reasons: dict[str, str],
) -> list[api.Line]:
    histories = [rules.history(i.track, held.get(i.track.name)) for i in items]
    if len(items) > 1:
        found = progression.drop_set_prescription(histories, rules.day)
    else:
        found = [progression.next_prescription(histories[0], rules.day)]
    lines = []
    for item, h, p in zip(items, histories, found, strict=True):
        kind: progression.Kind = "regular"
        if p.outcome == "deload":
            kind = "deload"
        elif h.held:
            kind = "hold"
        if item.track.name in overrides:
            p = _overridden(h, p, overrides[item.track.name])
            kind = "override"
        v = rules.program.variation(p.exercise.key)
        lines.append(
            api.Line(
                position=item.position,
                segment=item.segment,
                exercise=v.name,
                track=item.track.name,
                set_type=item.set_type,
                measure=v.domain.measure,
                per_side=v.laterality == "unilateral",
                outcome=p.outcome,
                flags=list(p.flags),
                kind=kind,
                targets=list(p.targets),
                load={k: list(x) for k, x in p.load.items()},
                load_kg=round(p.load_kg, 2),
                last_time=_last_time(rules, h),
                marks=_marks(v, p.load, request),
                override_reason=reasons.get(item.track.name),
                station=item.station,
                transition_note=item.transition_note,
                note=item.note,
                setup_note=v.setup_note,
            )
        )
    return lines


def _overridden(h: History, p: Prescription, c: api.Change) -> Prescription:
    """What the user stated for the day. A load over the rule's next step is refused (R8.20)."""
    load = p.load if c.load is None else {k: v for k, v in c.load.items() if v}
    e = p.exercise
    base = [x for x in h.exposures if x.kind in ("regular", "hold")]
    if base and base[-1].exercise.key == e.key:
        up = loads.next_load(e.slots, e.bodyweight, base[-1].load, h.params.p, h.body_kg)
        limit = max(p.load_kg, base[-1].kg, up.kg if up is not None else 0.0)
        if e.kg(load) > limit + loads.EPSILON:
            raise DomainError("out_of_range", "that load is past the next step of this exercise")
    else:
        e.kg(load)  # refuses parts the exercise does not have
    targets = tuple(float(x) for x in c.targets) if c.targets else p.targets
    return replace(p, load=load, targets=targets)


def load_options(v: Variation, kg: float) -> list[loads.Load]:
    """What an exercise could be carrying when the watch shows this many kilograms."""
    if kg <= loads.EPSILON:
        return [{}]
    return loads.loads_shown_as(v.domain.slots, v.domain.bodyweight, kg)


def next_of_every_track(conn: sa.Connection, day: date) -> list[tuple[str, Prescription]]:
    """What the rules ask for on a day, for each track with a history."""
    rules = _Rules(conn, day)
    out = []
    for track in rules.program.tracks.values():
        history = rules.history(track)
        if history.exposures:
            out.append((track.name, progression.next_prescription(history, day)))
    return out


def load_text(load: loads.Load) -> str:
    """The parts of a load as they are read during the session."""
    return "; ".join(f"{k}: {' + '.join(v)}" for k, v in load.items())


def _last_time(rules: _Rules, h: History) -> api.LastTime | None:
    if not h.exposures:
        return None
    x = h.exposures[-1]
    return api.LastTime(
        day=x.day,
        exercise=rules.program.variation(x.exercise.key).name,
        values=x.rounds(x.last_round),
        load={k: list(v) for k, v in x.load.items()},
        load_kg=round(x.kg, 2),
    )


def _marks(v: Variation, load: loads.Load, request: api.Request) -> list[str]:
    missing = {n.casefold() for n in request.unavailable}
    needs = [n for n in (*v.equipment, *load) if n.casefold() in missing]
    return [f"needs:{n}" for n in dict.fromkeys(needs)] + [
        f"loads:{r}" for r in request.sore if r in v.regions
    ]


def propose_session(
    conn: sa.Connection,
    day: date,
    session_type: str | None,
    unavailable: list[str],
    sore: list[api.Region],
    changes: list[api.Change],
    now: datetime,
) -> api.Proposal:
    known = {r.casefold() for r in conn.execute(sa.select(t.implement.c.name)).scalars()}
    if unknown := [n for n in unavailable if n.casefold() not in known]:
        raise DomainError("not_found", f"no implement {', '.join(unknown)}")
    request = api.Request(
        session_type=_session_type(conn, session_type, day).name,
        unavailable=unavailable,
        sore=sore,
        changes=changes,
    )
    lines = session_lines(conn, request, day)
    if not lines:
        raise DomainError("invalid_argument", "nothing is left in the session")
    q = t.training_proposal
    conn.execute(sa.delete(q).where(q.c.proposed_at < now - timedelta(days=PROPOSAL_DAYS)))
    proposal_id = inserted_id(
        conn.execute(
            sa.insert(q).values(
                proposed_at=now,
                day=day,
                request=request.model_dump(mode="json"),
                lines=[x.model_dump(mode="json") for x in lines],
            )
        )
    )
    return api.Proposal(
        proposal_id=proposal_id, day=day, session_type=request.session_type, exercises=lines
    )


def light_changes(
    conn: sa.Connection, session_type: str | None, day: date, changes: Sequence[api.Change] = ()
) -> list[api.Change]:
    """The same exercises in two sets without load. Stated for the day, so nothing progresses or
    stalls because of it (R8.32). What replaces one of them is light too."""
    request = api.Request(
        session_type=_session_type(conn, session_type, day).name, changes=list(changes)
    )
    return [
        api.Change(
            exercise=line.track,
            action="override",
            targets=[max(int(x), 1) for x in line.targets[:LIGHT_SETS]],
            load={},
            reason="light",
        )
        for line in session_lines(conn, request, day)
    ]


# Saving -------------------------------------------------------------------------------------------


def save_session(
    conn: sa.Connection, day: date, proposal_id: int, now: datetime
) -> api.TrainingDay:
    """Store an accepted proposal, in place of the session of its type still to be done."""
    q = t.training_proposal
    found = conn.execute(sa.select(q).where(q.c.id == proposal_id)).one_or_none()
    if found is None or found.day != day:
        raise DomainError("not_found", f"no proposal {proposal_id} for {day}; propose it again")
    request = api.Request.model_validate(found.request)
    lines = [api.Line.model_validate(x) for x in found.lines]
    if session_lines(conn, request, day) != lines:
        raise DomainError(
            "plan_changed", "something it was computed from changed; propose the session again"
        )
    type_id = _session_type(conn, request.session_type, day).id
    s = t.planned_session
    conn.execute(
        sa.update(s)
        .where(
            s.c.day == day,
            s.c.session_type_id == type_id,
            s.c.status == "saved",
            s.c.removed_at.is_(None),
        )
        .values(removed_at=now)
    )
    session_id = inserted_id(
        conn.execute(
            sa.insert(s).values(
                day=day,
                session_type_id=type_id,
                status="saved",
                request=request.model_dump(mode="json"),
            )
        )
    )
    program = read_program(conn, day)
    for line in lines:
        _store_line(conn, program, session_id, line)
    _store_holds(conn, day, request)
    return get_training_day(conn, day)


def track_id(conn: sa.Connection, track: Track) -> int:
    """An exercise the user added gets its own history from the day it is saved."""
    if track.id is not None:
        return track.id
    return inserted_id(
        conn.execute(
            sa.insert(t.track).values(
                name=track.name, rule=track.rule, exercise_id=track.start.id, start_load={}
            )
        )
    )


def _store_line(conn: sa.Connection, program: Program, session_id: int, line: api.Line) -> None:
    track = program.find(line.track)
    v = next(x for x in program.exercises.values() if x.name == line.exercise)
    prescription_id = inserted_id(
        conn.execute(
            sa.insert(t.prescription).values(
                planned_session_id=session_id,
                position=line.position,
                track_id=track_id(conn, track),
                exercise_id=v.id,
                params_id=v.params_id,
                set_type=line.set_type,
                segment=line.segment,
                kind=line.kind,
                rule_outcome=line.outcome,
                rule_inputs={
                    "flags": line.flags,
                    "marks": line.marks,
                    "last_time": line.last_time.model_dump(mode="json") if line.last_time else None,
                },
                override_reason=line.override_reason,
                station=line.station,
                transition_note=line.transition_note,
                note=line.note,
            )
        )
    )
    for n, target in enumerate(line.targets, start=1):
        for side in v.sides:
            conn.execute(
                sa.insert(t.prescribed_set).values(
                    prescription_id=prescription_id,
                    round=n,
                    side=side,
                    target=target,
                    load=line.load,
                )
            )


def _store_holds(conn: sa.Connection, day: date, request: api.Request) -> None:
    h = t.progression_hold
    wanted = [c for c in request.changes if c.action in ("hold", "release")]
    if not wanted:
        return
    rules = _Rules(conn, day)
    items = _template(conn, rules.program, _session_type(conn, request.session_type, day).id)
    for c in wanted:
        track = _in_session(rules, items, c.exercise)
        if track is None or track.id is None:
            raise DomainError("not_found", f"{c.exercise!r} is not in this session")
        is_open = track.id in rules.held
        if c.action == "hold" and not is_open:
            conn.execute(sa.insert(h).values(track_id=track.id, from_day=day, reason=c.reason))
        elif c.action == "release" and is_open:
            conn.execute(
                sa.update(h)
                .where(h.c.track_id == track.id, h.c.released_on.is_(None))
                .values(released_on=day)
            )


# Reading a day ------------------------------------------------------------------------------------


def stored_lines(conn: sa.Connection, program: Program, session_id: int) -> list[api.Line]:
    p, s = t.prescription, t.prescribed_set
    lines = []
    for r in conn.execute(
        sa.select(p).where(p.c.planned_session_id == session_id).order_by(p.c.position, p.c.id)
    ).all():
        sets = conn.execute(
            sa.select(s).where(s.c.prescription_id == r.id).order_by(s.c.round, s.c.id)
        ).all()
        v = program.exercises[r.exercise_id]
        lines.append(
            api.Line(
                position=r.position,
                segment=r.segment,
                exercise=v.name,
                track=program.tracks[r.track_id].name,
                set_type=r.set_type,
                measure=v.domain.measure,
                per_side=any(x.side for x in sets),
                outcome=r.rule_outcome,
                flags=r.rule_inputs["flags"],
                kind=r.kind,
                targets=[x.target for x in sets if x.side != "right"],
                load=sets[0].load,
                load_kg=round(v.domain.kg(sets[0].load), 2),
                last_time=r.rule_inputs["last_time"],
                marks=r.rule_inputs["marks"],
                override_reason=r.override_reason,
                station=r.station,
                transition_note=r.transition_note,
                note=r.note,
                setup_note=v.setup_note,
            )
        )
    return lines


def _outdated(
    conn: sa.Connection, stored: list[api.Line], request: api.Request, day: date
) -> list[api.OutdatedLine]:
    """What the rules would give now that the stored session does not say (R8.20a)."""
    try:
        current = {x.track: x for x in session_lines(conn, request, day)}
    except DomainError:  # the program changed under it: every line has to be looked at again
        current = {}

    def asked(x: api.Line) -> tuple[Any, ...]:
        return (x.exercise, x.load, x.targets, x.kind)

    out = [
        api.OutdatedLine(exercise=x.exercise, now=current.get(x.track))
        for x in stored
        if x.track not in current or asked(current[x.track]) != asked(x)
    ]
    known = {x.track for x in stored}
    return out + [
        api.OutdatedLine(exercise=x.exercise, now=x) for k, x in current.items() if k not in known
    ]


def get_training_day(conn: sa.Connection, day: date) -> api.TrainingDay:
    program = read_program(conn, day)
    types = _session_types(conn)
    s, h = t.planned_session, t.progression_hold
    planned = []
    for r in conn.execute(
        sa.select(s, t.session_type.c.name)
        .join(t.session_type, t.session_type.c.id == s.c.session_type_id)
        .where(s.c.day == day, s.c.removed_at.is_(None))
        .order_by(s.c.id)
    ).all():
        lines = stored_lines(conn, program, r.id)
        request = api.Request.model_validate(r.request)
        planned.append(
            api.PlannedSession(
                id=r.id,
                session_type=r.name,
                status=r.status,
                exercises=lines,
                on_watch=r.garmin_workout_id is not None,
                outdated=_outdated(conn, lines, request, day) if r.status == "saved" else [],
            )
        )
    x = t.training_session
    done = conn.execute(sa.select(x.c.id).where(x.c.day == day).order_by(x.c.id)).scalars().all()
    holds = conn.execute(sa.select(h).where(h.c.released_on.is_(None)).order_by(h.c.id)).all()
    week = training_week.planned_days(conn, [day])[0]
    suggested = next((x for x in week.sessions if x.kind != "run"), None)
    return api.TrainingDay(
        day=day,
        suggested_session=suggested.name if suggested is not None else None,
        suggested_light=suggested is not None and suggested.kind == "light",
        session_types=[y.name for y in types],
        planned=planned,
        done=[session_done(conn, i) for i in done],
        holds=[
            api.Hold(exercise=program.tracks[r.track_id].name, from_day=r.from_day, reason=r.reason)
            for r in holds
        ],
    )


def session_done(conn: sa.Connection, session_id: int) -> api.SessionDone:
    x, s, p, y = t.training_session, t.logged_set, t.planned_session, t.session_type
    session = conn.execute(
        sa.select(x, y.c.name.label("session_type"))
        .outerjoin(p, p.c.id == x.c.planned_session_id)
        .outerjoin(y, y.c.id == p.c.session_type_id)
        .where(x.c.id == session_id)
    ).one_or_none()
    if session is None:
        raise DomainError("not_found", f"no session {session_id}")
    rules = _Rules(conn, session.day)
    rows = conn.execute(
        sa.select(s, t.prescribed_set.c.target)
        .outerjoin(t.prescribed_set, t.prescribed_set.c.id == s.c.prescribed_set_id)
        .where(s.c.training_session_id == session_id, s.c.superseded_by.is_(None))
        .order_by(s.c.position, s.c.round, s.c.side)
    ).all()
    ahead = _Rules(conn, session.day + timedelta(days=1), until=session.day)
    exercises, missing = [], []
    for _, group in groupby(rows, key=lambda r: r.position):
        sets = list(group)
        v = rules.program.exercises[sets[0].exercise_id]
        track = rules.program.tracks[sets[0].track_id]
        p_next = progression.next_prescription(ahead.history(track), ahead.day)
        # Repetitions in reserve say nothing of a hold.
        reps = v.domain.measure == "reps"
        if reps and any(r.rir is None and r.set_type in ("working", "drop") for r in sets):
            missing.append(v.name)
        exercises.append(
            api.ExerciseDone(
                exercise=v.name,
                track=track.name,
                set_type=sets[0].set_type,
                measure=v.domain.measure,
                sets=[
                    api.SetDone(
                        number=r.round,
                        side=r.side,
                        value=r.reps if r.reps is not None else r.seconds,
                        target=r.target,
                        load=r.load,
                        load_kg=round(v.domain.kg(r.load), 2),
                        rir=r.rir,
                        note=r.note,
                    )
                    for r in sets
                ],
                next=api.Next(
                    outcome=p_next.outcome,
                    flags=list(p_next.flags),
                    exercise=ahead.program.variation(p_next.exercise.key).name,
                    targets=list(p_next.targets),
                    load={k: list(z) for k, z in p_next.load.items()},
                    load_kg=round(p_next.load_kg, 2),
                ),
            )
        )
    done_tracks = {e.track for e in exercises}
    planned = (
        stored_lines(conn, rules.program, session.planned_session_id)
        if session.planned_session_id
        else []
    )
    return api.SessionDone(
        id=session.id,
        day=session.day,
        session_type=session.session_type
        or type_by_exercises(templates(conn, rules.program), {r.track_id for r in rows}),
        exercises=exercises,
        not_done=[line.exercise for line in planned if line.track not in done_tracks],
        missing_rir=missing,
        note=session.note,
    )


# Logging ------------------------------------------------------------------------------------------


def log_session(
    conn: sa.Connection,
    day: date,
    logs: list[api.ExerciseLog],
    others_as_prescribed: bool,
    planned_session_id: int | None,
    note: str | None,
    now: datetime,
) -> api.SessionDone:
    """A session told by the user. It belongs to its planned one, when there is one (T8)."""
    program = read_program(conn, day)
    planned = pending(conn, day, planned_session_id)
    lines = stored_lines(conn, program, planned.id) if planned is not None else []
    done: dict[str, tuple[Track, api.ExerciseLog]] = {}
    for log in logs:
        wanted = log.exercise.strip().casefold()
        line = next(
            (x for x in lines if wanted in (x.track.casefold(), x.exercise.casefold())), None
        )
        track = program.find(line.track if line is not None else log.exercise)
        if track.name in done:
            raise DomainError("invalid_argument", f"{log.exercise} is there twice")
        if bool(log.sets) == log.as_prescribed:
            raise DomainError("invalid_argument", f"{log.exercise}: give its sets or as_prescribed")
        if log.as_prescribed and line is None:
            raise DomainError("invalid_argument", f"{log.exercise} was not planned for {day}")
        done[track.name] = (track, log)
    if others_as_prescribed:
        for x in lines:
            if x.track not in done:
                log = api.ExerciseLog(exercise=x.exercise, as_prescribed=True)
                done[x.track] = (program.find(x.track), log)
    if not done:
        raise DomainError("invalid_argument", "nothing was done: there is no set to log")
    refuse_repeated(conn, day, [k for k, _ in done.values()])
    session_id = inserted_id(
        conn.execute(
            sa.insert(t.training_session).values(
                day=planned.day if planned is not None else day,
                kind="strength",
                source="manual",
                planned_session_id=planned.id if planned is not None else None,
                logged_at=now,
                note=note,
            )
        )
    )
    if planned is not None:
        s = t.planned_session
        conn.execute(sa.update(s).where(s.c.id == planned.id).values(status="done"))
    order = {x.track: n for n, x in enumerate(lines)}
    ranked = sorted(done.items(), key=lambda kv: order.get(kv[0], len(order)))
    for position, (name, (track, log)) in enumerate(ranked, start=1):
        line = next((x for x in lines if x.track == name), None)
        _log_exercise(conn, program, session_id, position, track, log, line, planned)
    return session_done(conn, session_id)


def pending(conn: sa.Connection, day: date, planned_id: int | None) -> Any:
    s = t.planned_session
    query = sa.select(s).where(s.c.removed_at.is_(None), s.c.status == "saved").order_by(s.c.id)
    if planned_id is not None:
        found = conn.execute(query.where(s.c.id == planned_id)).one_or_none()
        if found is None:
            raise DomainError("not_found", f"no planned session {planned_id} still to be done")
        return found
    rows = conn.execute(query.where(s.c.day == day)).all()
    if len(rows) > 1:
        ids = ", ".join(str(r.id) for r in rows)
        raise DomainError("invalid_argument", f"say which planned session it was: {ids}")
    return rows[0] if rows else None


def refuse_repeated(
    conn: sa.Connection, day: date, tracks: list[Track], told_only: bool = False
) -> None:
    """The same work is never logged twice. Another activity of the watch is other work, so for it
    only what the user told by hand counts (`told_only`)."""
    s, x = t.logged_set, t.training_session
    before = set(
        conn.execute(
            sa.select(s.c.track_id)
            .join(x, x.c.id == s.c.training_session_id)
            .where(
                x.c.day == day,
                s.c.superseded_by.is_(None),
                x.c.source == "manual" if told_only else sa.true(),
            )
        ).scalars()
    )
    if twice := [k.name for k in tracks if k.id in before]:
        raise DomainError(
            "invalid_argument",
            f"already logged on {day}: {', '.join(twice)}; correct it with annotate_sets",
        )


def _log_exercise(
    conn: sa.Connection,
    program: Program,
    session_id: int,
    position: int,
    track: Track,
    log: api.ExerciseLog,
    line: api.Line | None,
    planned: Any,
) -> None:
    v = _exercise_done(conn, program, track, line)
    planned_sets = _planned_sets(conn, planned.id, track, line) if line is not None else {}
    load = log.load if log.load is not None else (line.load if line is not None else {})
    if log.as_prescribed:
        rows = [
            (n, side, api.SetIn(value=target)) for (n, side), (_, target) in planned_sets.items()
        ]
    else:
        rows = _numbered(log.sets, v)
    kind = "override" if log.one_off else (line.kind if line is not None else "regular")
    for n, side, done in rows:
        worn = {k: x for k, x in (done.load if done.load is not None else load).items() if x}
        v.domain.kg(worn)  # refuses parts the exercise does not have
        conn.execute(
            sa.insert(t.logged_set).values(
                training_session_id=session_id,
                position=position,
                track_id=track_id(conn, program.find(track.name)),
                exercise_id=v.id,
                prescribed_set_id=planned_sets[(n, side)][0] if (n, side) in planned_sets else None,
                set_type=line.set_type if line is not None else "working",
                kind=kind,
                round=n,
                side=side,
                **{v.domain.measure: done.value},
                load=worn,
                rir=done.rir,
                origin="manual",
                note=done.note,
            )
        )
        if track.id is None:  # its track exists from the first set on
            program = read_program(conn, date.max)
            track = program.find(track.name)


def _exercise_done(
    conn: sa.Connection, program: Program, track: Track, line: api.Line | None
) -> Variation:
    """The variation done: the planned one, or the one its history is on."""
    if line is not None:
        return next(x for x in program.exercises.values() if x.name == line.exercise)
    past = _exposures(conn, program, track, date.max)
    return program.variation(past[-1].exercise.key) if past else track.start


def _planned_sets(
    conn: sa.Connection, planned_id: int, track: Track, line: api.Line
) -> dict[tuple[int, api.Side | None], tuple[int, float]]:
    p, s = t.prescription, t.prescribed_set
    return {
        (r.round, r.side): (r.id, r.target)
        for r in conn.execute(
            sa.select(s)
            .join(p, p.c.id == s.c.prescription_id)
            .where(
                p.c.planned_session_id == planned_id,
                p.c.track_id == track.id,
                p.c.position == line.position,
            )
            .order_by(s.c.round, s.c.id)
        )
    }


def _numbered(sets: list[api.SetIn], v: Variation) -> list[tuple[int, api.Side | None, api.SetIn]]:
    """Number the sets as they were done. On a unilateral exercise a set without a side was the
    same on both."""
    if v.laterality != "unilateral":
        if any(x.side for x in sets):
            raise DomainError("invalid_argument", f"{v.name} has no sides")
        return [(n, None, x) for n, x in enumerate(sets, start=1)]
    out: list[tuple[int, api.Side | None, api.SetIn]] = []
    count: dict[api.Side, int] = {"left": 0, "right": 0}
    for x in sets:
        sides: tuple[api.Side, ...] = (x.side,) if x.side else ("left", "right")
        for side in sides:
            count[side] += 1
            out.append((count[side], side, x))
    return out


def annotate_sets(
    conn: sa.Connection, session_id: int, notes: list[api.SetNote], note: str | None
) -> api.AnnotateResult:
    """Add RIR or correct sets, named as the user counts them. One that fits no set is returned,
    never placed by guess (R8.20b). A changed set is a new row (I8)."""
    session = session_done(conn, session_id)
    if note is not None:
        x = t.training_session
        conn.execute(sa.update(x).where(x.c.id == session_id).values(note=note))
    program = read_program(conn, session.day)
    not_placed = []
    s = t.logged_set
    for change in notes:
        wanted = change.exercise.strip().casefold()
        done = next(
            (e for e in session.exercises if wanted in (e.exercise.casefold(), e.track.casefold())),
            None,
        )
        query = sa.select(s).where(
            s.c.training_session_id == session_id,
            s.c.superseded_by.is_(None),
            s.c.round == change.number,
        )
        if change.side is not None:
            query = query.where(s.c.side == change.side)
        rows = (
            conn.execute(query.where(s.c.track_id == program.find(done.track).id)).all()
            if done is not None
            else []
        )
        if not rows:
            not_placed.append(change)
        for row in rows:
            _rewrite(conn, program, row, change)
    return api.AnnotateResult(session=session_done(conn, session_id), not_placed=not_placed)


def _rewrite(conn: sa.Connection, program: Program, row: Any, change: api.SetNote) -> None:
    v = program.exercises[row.exercise_id]
    values = {k: x for k, x in row._mapping.items() if k not in ("id", "created_at")}
    if change.value is not None:
        values[v.domain.measure] = change.value
    if change.load is not None:
        values["load"] = {k: x for k, x in change.load.items() if x}
        v.domain.kg(values["load"])
    if change.rir is not None:
        values["rir"] = change.rir
    if change.note is not None:
        values["note"] = change.note
    new_id = inserted_id(conn.execute(sa.insert(t.logged_set).values(**values)))
    conn.execute(
        sa.update(t.logged_set).where(t.logged_set.c.id == row.id).values(superseded_by=new_id)
    )
