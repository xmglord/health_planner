"""Sessions to the watch and back (requirements §8.4 and §8.5, ADR 0008).

Garmin is called outside any database transaction. What was read is kept as it came before
anything is made of it, and only a session that ran its planned workout, with every set in its
place, is stored without asking (R8.17).
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from itertools import groupby
from typing import Any

import sqlalchemy as sa

from health_planner.api import training as api
from health_planner.db import schema as t
from health_planner.domain import loads, session_builder, set_matching
from health_planner.domain.errors import DomainError
from health_planner.domain.session_builder import Labels, Named, PlannedExercise
from health_planner.service import training
from health_planner.service.garmin import GRAMS, Activity, Watch
from health_planner.service.program import Program, Track, Variation, read_program
from health_planner.service.writes import idempotent, inserted_id


@dataclass(frozen=True)
class _Planned:
    """A planned set, in the order the watch asks for it."""

    id: int
    position: int
    number: int
    side: api.Side | None
    segment: int | None
    set_type: api.SetType
    kind: str
    target: float
    load: loads.Load
    variation: Variation
    track: Track
    note: str | None


def _planned_sets(conn: sa.Connection, program: Program, session_id: int) -> list[_Planned]:
    p, s = t.prescription, t.prescribed_set
    rows = conn.execute(
        sa.select(
            s,
            p.c.position,
            p.c.segment,
            p.c.set_type,
            p.c.kind,
            p.c.track_id,
            p.c.exercise_id,
            p.c.note,
        )
        .join(p, p.c.id == s.c.prescription_id)
        .where(p.c.planned_session_id == session_id)
        # The segments of a drop set follow each other inside each round.
        .order_by(p.c.position, s.c.round, p.c.segment, s.c.id)
    )
    return [
        _Planned(
            r.id,
            r.position,
            r.round,
            r.side,
            r.segment,
            r.set_type,
            r.kind,
            r.target,
            r.load,
            program.exercises[r.exercise_id],
            program.tracks[r.track_id],
            r.note,
        )
        for r in rows
    ]


# To the watch -------------------------------------------------------------------------------------


def _steps(
    conn: sa.Connection, planned: Sequence[_Planned], labels: Labels
) -> list[session_builder.Step]:
    e = t.exercise
    names = {
        r.id: Named(r.name, r.garmin_category, r.garmin_name, r.garmin_weighted_name)
        for r in conn.execute(
            sa.select(
                e.c.id, e.c.name, e.c.garmin_category, e.c.garmin_name, e.c.garmin_weighted_name
            )
        )
    }
    exercises = []
    for _, group in groupby(planned, key=lambda x: x.position):
        sets = list(group)
        first = sets[0]
        named = names[first.variation.id]
        if missing := [x.variation.name for x in sets if not names[x.variation.id].garmin_category]:
            raise DomainError("invalid_argument", f"{missing[0]} has no Garmin category")
        exercises.append(
            PlannedExercise(
                name=named.name,
                garmin_category=named.garmin_category,
                garmin_name=named.garmin_name,
                garmin_weighted_name=named.garmin_weighted_name,
                measure=first.variation.domain.measure,
                set_type=first.set_type,
                sets=tuple(
                    session_builder.PlannedSet(
                        round=x.number,
                        target=x.target,
                        side=x.side,
                        segment=x.segment,
                        load_kg=x.variation.domain.kg(x.load),
                        load_label=training.load_text(x.load) or None,
                        named=names[x.variation.id],
                    )
                    for x in sets
                ),
                note=first.note,
                setup_note=first.variation.setup_note,
            )
        )
    return session_builder.build_session(exercises, labels)


def was_run(planned_id: sa.ColumnElement[int] | int) -> sa.ColumnElement[bool]:
    """Whether a planned run was made: from its workout, or without starting it on the watch when
    the user said that it was that kind of run (R8.36)."""
    p, r = t.planned_run.alias(), t.run_log
    same = sa.and_(r.c.day == p.c.day, r.c.kind == p.c.kind, r.c.one_off.is_(False))
    return sa.exists().where(
        p.c.id == planned_id,
        sa.or_(r.c.planned_run_id == p.c.id, sa.and_(r.c.planned_run_id.is_(None), same)),
    )


def clear_removed(engine: sa.Engine, watch: Watch) -> None:
    """Delete from Garmin every workout whose session or run was taken out of its day, or is done
    and stored (R8.36). One that could not be deleted keeps its id, so the next call tries again."""
    done = {
        t.planned_session: t.planned_session.c.status == "done",
        t.planned_run: was_run(t.planned_run.c.id),
    }
    for table, is_done in done.items():
        with engine.connect() as conn:
            gone = conn.execute(
                sa.select(table.c.id, table.c.garmin_workout_id).where(
                    sa.or_(table.c.removed_at.is_not(None), is_done),
                    table.c.garmin_workout_id.is_not(None),
                )
            ).all()
        for r in gone:
            watch.delete(r.garmin_workout_id)
            with engine.begin() as conn:
                conn.execute(
                    sa.update(table).where(table.c.id == r.id).values(garmin_workout_id=None)
                )


def send(engine: sa.Engine, watch: Watch, day: date, labels: Labels) -> None:
    """Put the day's pending sessions on the watch, and take away the ones they replaced. Calling
    it again does only what is missing."""
    s = t.planned_session
    with engine.connect() as conn:
        program = read_program(conn, day)
        waiting = [
            (r.id, r.name, _steps(conn, _planned_sets(conn, program, r.id), labels))
            for r in conn.execute(
                sa.select(s.c.id, t.session_type.c.name)
                .join(t.session_type, t.session_type.c.id == s.c.session_type_id)
                .where(
                    s.c.day == day,
                    s.c.status == "saved",
                    s.c.removed_at.is_(None),
                    s.c.garmin_workout_id.is_(None),
                )
                .order_by(s.c.id)
            ).all()
        ]
    for session_id, name, steps in waiting:
        workout_id = watch.send(name, steps, day)
        with engine.begin() as conn:
            conn.execute(
                sa.update(s).where(s.c.id == session_id).values(garmin_workout_id=workout_id)
            )
    clear_removed(engine, watch)


def save_and_send(
    engine: sa.Engine,
    watch: Watch,
    labels: Labels,
    day: date,
    proposal_id: int | None,
    key: str,
    now: datetime,
    tool: str,
    send_to_watch: bool = True,
) -> api.SaveResult:
    """Store an accepted proposal and put it on the watch. The plan stays when Garmin does not
    answer; the same call, or one without a proposal, tries the watch again."""
    if proposal_id is not None:
        saved = idempotent(
            engine,
            tool,
            key,
            {"proposal_id": proposal_id, "day": day.isoformat()},
            api.TrainingDay,
            lambda conn: training.save_session(conn, day, proposal_id, now),
        )
        if not send_to_watch:
            return api.SaveResult(training_day=saved, on_watch=False, watch_problem=None)
    problem = None
    try:
        send(engine, watch, day, labels)
    except DomainError as e:
        problem = e.message
    with engine.connect() as conn:
        state = training.get_training_day(conn, day)
    pending = [p for p in state.planned if p.status == "saved"]
    on_watch = bool(pending) and all(p.on_watch for p in pending)
    return api.SaveResult(training_day=state, on_watch=on_watch, watch_problem=problem)


# Back from it -------------------------------------------------------------------------------------


def _read_sets(activity: Activity, names: dict[tuple[str, str | None], str], ran_plan: bool) -> Any:
    """The active sets. A name counts only when the planned workout gave it (R8.18)."""
    out = []
    active = [x for x in activity.sets.get("exerciseSets") or [] if x.get("setType") == "ACTIVE"]
    for index, x in enumerate(active, start=1):
        guesses = x.get("exercises") or []
        given = max(guesses, key=lambda e: e.get("probability") or 0) if guesses else {}
        key = (given.get("category", ""), given.get("name"))
        out.append(
            set_matching.ReadSet(
                index=index,
                exercise=names.get(key, "?") if ran_plan and guesses else None,
                reps=x.get("repetitionCount") or None,
                seconds=round(x["duration"], 1) if x.get("duration") else None,
                # Seen in real sets: -1 g for no load, and 4562 g for what was typed as 4.5 kg.
                weight_kg=loads.watch_kg(max(0.0, x.get("weight") or 0.0) / GRAMS),
            )
        )
    return out


def _names(conn: sa.Connection) -> dict[tuple[str, str | None], str]:
    """What the watch calls each exercise. Those it only knows by their category share a name, so
    it proves nothing between them; the plan's order does."""
    e = t.exercise
    out: dict[tuple[str, str | None], str] = {}
    for category, plain, weighted in conn.execute(
        sa.select(e.c.garmin_category, e.c.garmin_name, e.c.garmin_weighted_name)
    ):
        for name in {plain, weighted or plain}:
            out[(category, name)] = f"{category}/{plain}"
    return out


def _garmin_name(conn: sa.Connection, v: Variation) -> str:
    e = t.exercise
    r = conn.execute(sa.select(e.c.garmin_category, e.c.garmin_name).where(e.c.id == v.id)).one()
    return f"{r.garmin_category}/{r.garmin_name}"


def _match(
    conn: sa.Connection, planned: Sequence[_Planned], read: Sequence[set_matching.ReadSet]
) -> set_matching.Matching:
    offsets = {
        r.id: r.setup_offset_s
        for r in conn.execute(sa.select(t.exercise.c.id, t.exercise.c.setup_offset_s))
    }
    return set_matching.match_sets(
        [
            set_matching.PlannedSet(
                id=str(x.id),
                exercise=_garmin_name(conn, x.variation),
                measure=x.variation.domain.measure,
                target=x.target,
                load_kg=x.variation.domain.kg(x.load),
                setup_offset_s=offsets[x.variation.id],
            )
            for x in planned
        ],
        read,
    )


@dataclass(frozen=True)
class _Reading:
    """An activity against its plan, before anybody confirms it."""

    activity: Activity
    planned_id: int | None
    ran_plan: bool
    planned: dict[int, _Planned]
    read: dict[int, set_matching.ReadSet]
    pairs: dict[int, set_matching.Pair]  # by the read set
    missing: tuple[str, ...]


def _reading(conn: sa.Connection, program: Program, activity: Activity, day: date) -> _Reading:
    s = t.planned_session
    pending = conn.execute(
        sa.select(s.c.id, s.c.garmin_workout_id)
        .where(s.c.day == day, s.c.status == "saved", s.c.removed_at.is_(None))
        .order_by(s.c.id)
    ).all()
    ran = [r.id for r in pending if r.garmin_workout_id in activity.workout_ids]
    # Without its workout, it can only be the day's session when there is just one.
    planned_id = ran[0] if ran else pending[0].id if len(pending) == 1 else None
    planned = _planned_sets(conn, program, planned_id) if planned_id is not None else []
    read = _read_sets(activity, _names(conn), bool(ran))
    m = _match(conn, planned, read)
    return _Reading(
        activity,
        planned_id,
        bool(ran),
        {x.id: x for x in planned},
        {x.index: x for x in read},
        {p.read: p for p in m.pairs},
        m.missing,
    )


def _shown(r: _Reading) -> list[api.WatchSet]:
    out = []
    for index, x in r.read.items():
        pair = r.pairs.get(index)
        planned = r.planned[int(pair.planned)] if pair is not None else None
        questions: list[Any] = []
        options: list[loads.Load] = []
        if pair is None or planned is None:
            questions.append("which_exercise")
        else:
            if pair.name_conflict:
                questions.append("other_name")
            if pair.load_precision == "watch_rounded":
                options = training.load_options(planned.variation, x.weight_kg)
                if len(options) != 1:
                    questions.append("which_load")
            if not pair.value:
                questions.append("how_many")
        out.append(
            api.WatchSet(
                index=index,
                watch_name=x.exercise if r.ran_plan and x.exercise != "?" else None,
                reps=x.reps,
                seconds=x.seconds,
                watch_kg=x.weight_kg,
                exercise=planned.variation.name if planned else None,
                number=planned.number if planned else None,
                side=planned.side if planned else None,
                target=planned.target if planned else None,
                questions=questions,
                load_options=[{k: list(v) for k, v in o.items()} for o in options],
            )
        )
    return out


def _described(r: _Reading, stored: api.SessionDone | None) -> api.WatchReading:
    return api.WatchReading(
        activity_id=r.activity.id,
        started_at=r.activity.started_at,
        planned_session_id=r.planned_id,
        ran_plan=r.ran_plan,
        stored=stored,
        sets=_shown(r) if stored is None else [],
        missing=[
            f"{p.variation.name} {p.number}" + (f" {p.side}" if p.side else "")
            for p in (r.planned[int(m)] for m in r.missing)
        ],
        not_placed=[],
    )


def read_session(
    engine: sa.Engine, watch: Watch, day: date, rir: list[api.SetNote], now: datetime
) -> api.ReadResult:
    """What Garmin has for a day that is not stored yet. A session done past midnight, or moved to
    the next morning, is still its planned day's when it ran its workout (T8)."""
    found = watch.strength(day, day + timedelta(days=1))
    readings = []
    with engine.begin() as conn:
        x = t.training_session
        known = set(
            conn.execute(
                sa.select(x.c.garmin_activity_id).where(x.c.garmin_activity_id.is_not(None))
            ).scalars()
        )
        for activity in found:
            if activity.id in known:
                continue
            program = read_program(conn, day)
            r = _reading(conn, program, activity, day)
            if not r.ran_plan and not activity.started_at.startswith(day.isoformat()):
                continue  # the next day's own session
            _keep(conn, activity, now)
            fits = r.ran_plan and not r.missing and len(r.pairs) == len(r.read)
            if not fits or any(s.questions for s in _shown(r)):
                readings.append(_described(r, None))
                continue
            session_id = _store(conn, program, r, day, {}, "watch_planned", now)
            described = _described(r, training.session_done(conn, session_id))
            if rir:
                noted = training.annotate_sets(conn, session_id, rir, None)
                described.stored, described.not_placed = noted.session, noted.not_placed
            readings.append(described)
    return api.ReadResult(readings=readings)


def _keep(conn: sa.Connection, activity: Activity, now: datetime) -> None:
    conn.execute(
        sa.insert(t.garmin_snapshot).values(
            garmin_activity_id=activity.id,
            read_at=now,
            workout_ids=list(activity.workout_ids),
            payload={"started_at": activity.started_at, "sets": activity.sets},
        )
    )


def _kept(conn: sa.Connection, activity_id: int) -> Activity:
    g = t.garmin_snapshot
    row = conn.execute(
        sa.select(g).where(g.c.garmin_activity_id == activity_id).order_by(g.c.id.desc())
    ).first()
    if row is None:
        raise DomainError("not_found", f"activity {activity_id} was not read; read_session first")
    return Activity(
        activity_id, row.payload["started_at"], tuple(row.workout_ids), row.payload["sets"]
    )


def confirm_mapping(
    conn: sa.Connection,
    day: date,
    activity_id: int,
    answers: list[api.SetAnswer],
    rir: list[api.SetNote],
    note: str | None,
    now: datetime,
) -> api.AnnotateResult:
    """Store an activity as the user says it was: the proposal, with their answers on top."""
    x = t.training_session
    if conn.execute(sa.select(x.c.id).where(x.c.garmin_activity_id == activity_id)).first():
        raise DomainError("invalid_argument", "it is already stored; correct it with annotate_sets")
    program = read_program(conn, day)
    r = _reading(conn, program, _kept(conn, activity_id), day)
    said = {a.index: a for a in answers}
    if unknown := sorted(set(said) - set(r.read)):
        raise DomainError("invalid_argument", f"the activity has no set {unknown[0]}")
    for s in _shown(r):
        a = said.get(s.index)
        if a is not None and a.discard:
            continue
        open_questions = {
            "which_exercise": a is None or a.exercise is None,
            "other_name": a is None or a.exercise is None,
            "which_load": a is None or a.load is None,
            "how_many": a is None or a.value is None,
        }
        if left := [q for q in s.questions if open_questions[q]]:
            raise DomainError(
                "invalid_argument", f"set {s.index} still needs an answer: {', '.join(left)}"
            )
    session_id = _store(conn, program, r, day, said, "watch_confirmed", now)
    return training.annotate_sets(conn, session_id, rir, note)


@dataclass(frozen=True)
class _Done:
    track: Track
    variation: Variation
    planned: _Planned | None
    side: api.Side | None
    value: float
    load: loads.Load
    index: int


def _resolve(program: Program, r: _Reading, said: dict[int, api.SetAnswer]) -> Iterable[_Done]:
    for index, x in r.read.items():
        a = said.get(index) or api.SetAnswer(index=index)
        if a.discard:
            continue
        pair = r.pairs.get(index)
        planned = r.planned[int(pair.planned)] if pair is not None else None
        if a.exercise is not None:
            wanted = a.exercise.strip().casefold()
            named = [
                p
                for p in r.planned.values()
                if wanted in (p.variation.name.casefold(), p.track.name.casefold())
            ]
            if planned not in named:
                planned = None
            track = named[0].track if named else program.find(a.exercise)
            variation = named[0].variation if named else track.start
        elif planned is not None:
            track, variation = planned.track, planned.variation
        else:
            continue  # asked for before getting here
        value = a.value
        if value is None:
            if planned is not None and pair is not None:
                value = pair.value
            else:
                value = x.seconds if variation.domain.measure == "seconds" else x.reps
        if not value:
            raise DomainError("invalid_argument", f"set {index}: say how much was done")
        load: loads.Load
        if a.load is not None:
            load = {k: v for k, v in a.load.items() if v}
        elif planned is not None and pair is not None and pair.load_precision == "exact":
            load = planned.load
        else:
            options = training.load_options(variation, x.weight_kg)
            if len(options) != 1:
                raise DomainError(
                    "invalid_argument", f"set {index}: say which load weighed {x.weight_kg} kg"
                )
            load = options[0]
        side = a.side or (planned.side if planned is not None else None)
        if (variation.laterality == "unilateral") != (side is not None):
            raise DomainError("invalid_argument", f"set {index}: say which side, or none")
        yield _Done(track, variation, planned, side, value, load, index)


def _store(
    conn: sa.Connection,
    program: Program,
    r: _Reading,
    day: date,
    said: dict[int, api.SetAnswer],
    origin: str,
    now: datetime,
) -> int:
    done = list(_resolve(program, r, said))
    if not done:
        raise DomainError("invalid_argument", "nothing was done: there is no set to store")
    training.refuse_repeated(conn, day, [d.track for d in done], told_only=True)
    session_id = inserted_id(
        conn.execute(
            sa.insert(t.training_session).values(
                day=day,
                kind="strength",
                source="garmin",
                planned_session_id=r.planned_id,
                garmin_activity_id=r.activity.id,
                logged_at=now,
            )
        )
    )
    if r.planned_id is not None:
        s = t.planned_session
        conn.execute(sa.update(s).where(s.c.id == r.planned_id).values(status="done"))
    lines = {p.track.name: p for p in r.planned.values()}
    order: dict[str, int] = {}
    tracks: dict[str, int] = {}
    used: dict[tuple[str, api.Side | None], set[int]] = {}
    for d in done:  # planned sets keep their number; the rest follow them
        if d.planned is not None:
            used.setdefault((d.track.name, d.side), set()).add(d.planned.number)
    for d in done:
        name = d.track.name
        position = order.setdefault(name, len(order) + 1)
        if name not in tracks:
            tracks[name] = training.track_id(conn, d.track)
        numbers = used.setdefault((name, d.side), set())
        if d.planned is not None:
            number = d.planned.number
        else:
            number = max(numbers, default=0) + 1
            numbers.add(number)
        line = lines.get(name)
        conn.execute(
            sa.insert(t.logged_set).values(
                training_session_id=session_id,
                position=position,
                track_id=tracks[name],
                exercise_id=d.variation.id,
                prescribed_set_id=d.planned.id if d.planned is not None else None,
                set_type=line.set_type if line is not None else "working",
                kind=line.kind if line is not None else "regular",
                round=number,
                side=d.side,
                **{d.variation.domain.measure: d.value},
                load={k: list(v) for k, v in d.load.items()},
                origin=origin,
                garmin_set_index=d.index,
            )
        )
    return session_id
