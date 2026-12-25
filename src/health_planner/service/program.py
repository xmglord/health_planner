"""The training program: its file, how it is loaded, and how the rules read it (architecture §7.4).

The program changes rarely, so an operator command loads it whole from a JSON file (§8.6,
`edit_program`). The real file is private and stays out of this repository. Rows are matched by
name: what the file no longer names is retired, never deleted, because history points at it.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Annotated, Any, Literal, Self

import sqlalchemy as sa
from pydantic import BaseModel, ConfigDict, Field, model_validator

from health_planner.api.training import Region, SetType
from health_planner.db import schema as t
from health_planner.domain import loads, progression
from health_planner.domain.errors import DomainError
from health_planner.service.writes import inserted_id

LOADED = ("fixed_set", "configurable")  # the kinds an exercise can carry as kilograms

Name = Annotated[str, Field(min_length=1, max_length=120)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PartIn(_Strict):
    label: Name
    load: float | None = Field(default=None, gt=0)
    base: bool = False
    measured: bool = False


class ImplementIn(_Strict):
    name: Name
    kind: Literal["fixed_set", "configurable", "ordinal", "equipment"]
    unit: Literal["kg", "lb"] | None = None
    loads: list[PartIn] = []


class SlotIn(_Strict):
    implement: Name
    count: int = Field(default=1, ge=1, le=4)


class ExerciseIn(_Strict):
    name: Name
    measure: Literal["reps", "seconds"] = "reps"
    laterality: Literal["bilateral", "unilateral", "alternating"] = "bilateral"
    bodyweight: bool = True
    big_jump: bool = False
    r_min: int = Field(ge=1)
    r_max: int = Field(ge=1)
    p: float = Field(default=0.05, ge=0.02, le=0.10)
    sessions_to_advance: int = Field(default=2, ge=1)
    revert_margin: int = Field(default=2, ge=0)
    jump_margin: int = Field(default=2, ge=0)
    stall_exposures: int = Field(default=3, ge=2)
    working_sets: int = Field(default=3, ge=1, le=10)
    max_sets: int = Field(default=6, ge=1, le=10)
    slots: list[SlotIn] = []
    equipment: list[Name] = []
    regions: list[Region] = []
    garmin_category: str | None = None
    garmin_name: str | None = None
    garmin_weighted_name: str | None = None
    garmin_aliases: list[str] = []
    setup_note: str | None = None
    setup_offset_s: int = Field(default=0, ge=0)


class LadderIn(_Strict):
    name: Name
    rungs: list[Name] = Field(min_length=2, description="Exercises, easiest first")


class TrackIn(_Strict):
    name: Name
    exercise: Name = Field(description="Where it starts: the exercise of today")
    rule: progression.Rule = "double_progression"
    start_load: dict[str, list[str]] = {}


class ItemIn(_Strict):
    track: Name
    set_type: SetType = "working"
    segment: int | None = Field(default=None, ge=1)
    station: str | None = None
    transition_note: str | None = None
    note: str | None = None


class SessionTypeIn(_Strict):
    name: Name
    weekdays: list[Annotated[int, Field(ge=0, le=6)]] = Field(default=[], description="0 is Monday")
    note: str | None = None
    items: list[ItemIn] = Field(min_length=1)


class ProgramIn(_Strict):
    implements: list[ImplementIn] = []
    exercises: list[ExerciseIn] = Field(min_length=1)
    ladders: list[LadderIn] = []
    tracks: list[TrackIn] = Field(min_length=1)
    session_types: list[SessionTypeIn] = Field(min_length=1)

    @model_validator(mode="after")
    def names_resolve(self) -> Self:
        problems: list[str] = []

        def unique(what: str, names: Sequence[str]) -> set[str]:
            seen: set[str] = set()
            for n in names:
                if n.casefold() in seen:
                    problems.append(f"{what} {n!r} is there twice")
                seen.add(n.casefold())
            return set(names)

        def known(where: str, name: str, names: set[str]) -> None:
            if name not in names:
                problems.append(f"{where}: {name!r} is not defined")

        implements = unique("implement", [i.name for i in self.implements])
        loaded = {i.name for i in self.implements if i.kind in LOADED}
        exercises = unique("exercise", [e.name for e in self.exercises])
        tracks = unique("track", [x.name for x in self.tracks])
        unique("session type", [s.name for s in self.session_types])
        unique("ladder", [x.name for x in self.ladders])
        unique("ladder rung", [r for x in self.ladders for r in x.rungs])
        for i in self.implements:
            unique(f"{i.name}: part", [x.label for x in i.loads])
            if i.kind in LOADED and (i.unit is None or any(x.load is None for x in i.loads)):
                problems.append(f"{i.name}: a loaded implement needs a unit and every load")
        for e in self.exercises:
            if e.r_max < e.r_min:
                problems.append(f"{e.name}: r_max is under r_min")
            for s in e.slots:
                known(f"{e.name}, slot", s.implement, loaded)
            for q in e.equipment:
                known(f"{e.name}, equipment", q, implements)
        for x in self.ladders:
            for r in x.rungs:
                known(f"ladder {x.name}", r, exercises)
        rungs = {r for x in self.ladders for r in x.rungs}
        for k in self.tracks:
            known(f"track {k.name}", k.exercise, exercises)
            if k.rule == "ladder" and k.exercise not in rungs:
                problems.append(f"track {k.name}: {k.exercise!r} is on no ladder")
        for y in self.session_types:
            for item in y.items:
                known(f"session {y.name}", item.track, tracks)
                if (item.set_type == "drop") != (item.segment is not None):
                    problems.append(f"session {y.name}, {item.track}: a segment is for drop sets")
        if problems:
            raise ValueError("; ".join(problems))
        return self


# Loading ------------------------------------------------------------------------------------------


def _upsert(
    conn: sa.Connection,
    table: sa.Table,
    match: dict[str, Any],
    values: dict[str, Any],
    changes: list[str],
    what: str,
) -> int:
    row = conn.execute(
        sa.select(table).where(*(table.c[k] == v for k, v in match.items()))
    ).one_or_none()
    if row is None:
        changes.append(f"new {what}")
        return inserted_id(conn.execute(sa.insert(table).values(**match, **values)))
    differs = sorted(k for k, v in values.items() if getattr(row, k) != v)
    if differs:
        changes.append(f"{what}: {', '.join(differs)}")
        conn.execute(sa.update(table).where(table.c.id == row.id).values(**values))
    return int(row.id)


def _retire(
    conn: sa.Connection, table: sa.Table, keep: list[int], now: datetime, what: str
) -> list[str]:
    gone = conn.execute(
        sa.select(table.c.id, table.c.name).where(
            table.c.retired_at.is_(None), table.c.id.not_in(keep)
        )
    ).all()
    if gone:
        conn.execute(
            sa.update(table).where(table.c.id.in_([r.id for r in gone])).values(retired_at=now)
        )
    return [f"retired {what} {r.name}" for r in gone]


def _replace_links(
    conn: sa.Connection,
    table: sa.Table,
    exercise_id: int,
    rows: list[dict[str, int]],
    changes: list[str],
    what: str,
) -> None:
    fields = [c for c in table.c if c.name not in ("id", "exercise_id")]
    stored = [
        dict(r._mapping)
        for r in conn.execute(
            sa.select(*fields).where(table.c.exercise_id == exercise_id).order_by(table.c.id)
        )
    ]
    if stored == rows:
        return
    if stored:
        changes.append(what)
    conn.execute(sa.delete(table).where(table.c.exercise_id == exercise_id))
    for row in rows:
        conn.execute(sa.insert(table).values(exercise_id=exercise_id, **row))


PARAMS = tuple(
    c.name
    for c in t.progression_params.c
    if c.name not in ("id", "created_at", "exercise_id", "effective_from")
)


def _params(conn: sa.Connection, e: ExerciseIn, eid: int, day: date, changes: list[str]) -> None:
    q = t.progression_params
    last = conn.execute(
        sa.select(q)
        .where(q.c.exercise_id == eid)
        .order_by(q.c.effective_from.desc(), q.c.id.desc())
    ).first()
    values = {name: getattr(e, name) for name in PARAMS}
    if last is not None:
        differs = [k for k, v in values.items() if getattr(last, k) != v]
        if not differs:
            return
        changes.append(f"{e.name}: {', '.join(differs)} from {day}")
    # The first parameters reach back over any history; a change only applies from its day (T2).
    conn.execute(
        sa.insert(q).values(
            exercise_id=eid, effective_from=day if last is not None else date.min, **values
        )
    )


def load_program(conn: sa.Connection, p: ProgramIn, day: date, now: datetime) -> list[str]:
    """Bring the tables to what the file says and list what changed. The caller commits it, or
    rolls it back for a dry run."""
    changes: list[str] = []
    implements: dict[str, int] = {}
    for i in p.implements:
        iid = implements[i.name] = _upsert(
            conn,
            t.implement,
            {"name": i.name},
            {"kind": i.kind, "unit": i.unit},
            changes,
            f"implement {i.name}",
        )
        kept = [
            _upsert(
                conn,
                t.implement_load,
                {"implement_id": iid, "label": x.label},
                {
                    "load": x.load,
                    "level": n,
                    "base": x.base,
                    "measured": x.measured,
                    "retired_at": None,
                },
                changes,
                f"{i.name}, {x.label}",
            )
            for n, x in enumerate(i.loads)
        ]
        w = t.implement_load
        conn.execute(
            sa.update(w)
            .where(w.c.implement_id == iid, w.c.retired_at.is_(None), w.c.id.not_in(kept))
            .values(retired_at=now)
        )
    ladders = {
        x.name: _upsert(conn, t.ladder, {"name": x.name}, {}, changes, f"ladder {x.name}")
        for x in p.ladders
    }
    rungs = {r: (ladders[x.name], n) for x in p.ladders for n, r in enumerate(x.rungs)}
    exercises: dict[str, int] = {}
    for e in p.exercises:
        ladder_id, rung = rungs.get(e.name, (None, None))
        same = (
            "measure",
            "laterality",
            "bodyweight",
            "big_jump",
            "regions",
            "garmin_category",
            "garmin_name",
            "garmin_weighted_name",
            "garmin_aliases",
            "setup_note",
            "setup_offset_s",
        )
        values = {k: getattr(e, k) for k in same} | {"ladder_id": ladder_id, "rung": rung}
        eid = exercises[e.name] = _upsert(
            conn,
            t.exercise,
            {"name": e.name},
            values | {"retired_at": None},
            changes,
            f"exercise {e.name}",
        )
        _params(conn, e, eid, day, changes)
        slots = [{"implement_id": implements[s.implement], "count": s.count} for s in e.slots]
        needs = [{"implement_id": implements[q]} for q in e.equipment]
        _replace_links(conn, t.exercise_slot, eid, slots, changes, f"{e.name}: its loads")
        _replace_links(conn, t.exercise_equipment, eid, needs, changes, f"{e.name}: its equipment")
    changes += _retire(conn, t.exercise, list(exercises.values()), now, "exercise")
    tracks = {
        k.name: _upsert(
            conn,
            t.track,
            {"name": k.name},
            {"rule": k.rule, "exercise_id": exercises[k.exercise], "start_load": k.start_load},
            changes,
            f"track {k.name}",
        )
        for k in p.tracks
    }
    types = []
    for y in p.session_types:
        yid = _upsert(
            conn,
            t.session_type,
            {"name": y.name},
            {"weekdays": y.weekdays, "note": y.note, "retired_at": None},
            changes,
            f"session {y.name}",
        )
        types.append(yid)
        _template(conn, y, yid, tracks, now, changes)
    changes += _retire(conn, t.session_type, types, now, "session")
    program = read_program(conn, day)
    for k in program.tracks.values():  # a start load the exercise cannot carry stops the load
        k.start.domain.kg(k.start_load)
    done = sa.select(t.logged_set.c.exercise_id, t.logged_set.c.load)
    for r in conn.execute(done):  # so does taking away a part some past session used
        program.exercises[r.exercise_id].domain.kg(r.load)
    return changes


def _template(
    conn: sa.Connection,
    y: SessionTypeIn,
    yid: int,
    tracks: dict[str, int],
    now: datetime,
    changes: list[str],
) -> None:
    rows: list[dict[str, Any]] = []
    position = 0
    for n, item in enumerate(y.items):
        before = y.items[n - 1].segment if n else None
        same_drop = item.segment is not None and before is not None and item.segment > before
        position += 0 if same_drop else 1
        rows.append(
            {
                "position": position,
                "track_id": tracks[item.track],
                **item.model_dump(exclude={"track"}),
            }
        )
    m = t.session_template_item
    live = (m.c.session_type_id == yid, m.c.removed_at.is_(None))
    fields = [m.c[k] for k in rows[0]]
    stored = [
        dict(r._mapping)
        for r in conn.execute(sa.select(*fields).where(*live).order_by(m.c.position, m.c.id))
    ]
    if stored == rows:
        return
    if stored:
        changes.append(f"session {y.name}: its exercises")
    conn.execute(sa.update(m).where(*live).values(removed_at=now))
    for row in rows:
        conn.execute(sa.insert(m).values(session_type_id=yid, **row))


# Reading ------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Variation:
    """An exercise as stored, with what the rules need of it."""

    id: int
    name: str
    domain: progression.Exercise
    laterality: str
    params_id: int
    params: progression.Params
    equipment: tuple[str, ...]
    regions: tuple[str, ...]
    setup_note: str | None
    retired: bool

    @property
    def sides(self) -> tuple[Literal["left", "right"] | None, ...]:
        return ("left", "right") if self.laterality == "unilateral" else (None,)


@dataclass(frozen=True)
class Track:
    id: int | None  # None until a session with it is saved: an exercise no template names
    name: str
    rule: progression.Rule
    start: Variation
    start_load: loads.Load
    ladder: tuple[Variation, ...]  # easiest first; one when it is on none


@dataclass(frozen=True)
class Program:
    exercises: Mapping[int, Variation]
    tracks: Mapping[int, Track]

    def variation(self, key: str) -> Variation:
        return self.exercises[int(key)]

    def find(self, name: str) -> Track:
        """The track the user means by its name or by its exercise's; or one for an exercise that
        has none yet, which starts its own history."""
        wanted = name.strip().casefold()
        for k in self.tracks.values():
            if k.name.casefold() == wanted:
                return k
        starts = [k for k in self.tracks.values() if k.start.name.casefold() == wanted]
        if starts:
            return starts[0]
        for v in self.exercises.values():
            if v.name.casefold() == wanted and not v.retired:
                return Track(None, v.name, "double_progression", v, {}, (v,))
        names = sorted(v.name for v in self.exercises.values() if not v.retired)
        raise DomainError("not_found", f"no exercise {name!r}; there are: {', '.join(names)}")


def read_program(conn: sa.Connection, day: date) -> Program:
    """Everything the rules read about the program on a day."""
    slots = _slots(conn)
    needs: dict[int, list[str]] = {}
    for r in conn.execute(
        sa.select(t.exercise_equipment.c.exercise_id, t.implement.c.name)
        .join(t.implement, t.implement.c.id == t.exercise_equipment.c.implement_id)
        .order_by(t.exercise_equipment.c.id)
    ):
        needs.setdefault(r.exercise_id, []).append(r.name)
    q = t.progression_params
    params = {
        r.exercise_id: r
        for r in conn.execute(
            sa.select(q).where(q.c.effective_from <= day).order_by(q.c.effective_from, q.c.id)
        )
    }
    exercises: dict[int, Variation] = {}
    on_ladder: dict[int, list[Variation]] = {}
    for e in conn.execute(sa.select(t.exercise).order_by(t.exercise.c.rung, t.exercise.c.id)):
        x = params[e.id]
        v = exercises[e.id] = Variation(
            id=e.id,
            name=e.name,
            domain=progression.Exercise(
                key=str(e.id),
                measure=e.measure,
                r_min=x.r_min,
                r_max=x.r_max,
                slots=tuple(slots.get(e.id, ())),
                bodyweight=e.bodyweight,
                big_jump=e.big_jump,
            ),
            laterality=e.laterality,
            params_id=x.id,
            params=progression.Params(
                x.p,
                x.sessions_to_advance,
                x.revert_margin,
                x.jump_margin,
                x.stall_exposures,
                x.working_sets,
                x.max_sets,
            ),
            equipment=tuple(needs.get(e.id, ())),
            regions=tuple(e.regions),
            setup_note=e.setup_note,
            retired=e.retired_at is not None,
        )
        if e.ladder_id is not None and not v.retired:
            on_ladder.setdefault(e.ladder_id, []).append(v)
    ladder_of = {v.id: tuple(vs) for vs in on_ladder.values() for v in vs}
    tracks = {
        k.id: Track(
            k.id,
            k.name,
            k.rule,
            exercises[k.exercise_id],
            k.start_load,
            ladder_of.get(k.exercise_id, ()) if k.rule == "ladder" else (exercises[k.exercise_id],),
        )
        for k in conn.execute(sa.select(t.track).order_by(t.track.c.id))
    }
    return Program(exercises, tracks)


def _slots(conn: sa.Connection) -> dict[int, list[loads.Slot]]:
    parts: dict[int, list[loads.Part]] = {}
    w = t.implement_load
    for r in conn.execute(
        sa.select(w).where(w.c.retired_at.is_(None), w.c.load.is_not(None)).order_by(w.c.level)
    ):
        parts.setdefault(r.implement_id, []).append(loads.Part(r.label, r.load, r.base))
    slots: dict[int, list[loads.Slot]] = {}
    for r in conn.execute(
        sa.select(
            t.exercise_slot.c.exercise_id,
            t.exercise_slot.c.count.label("how_many"),
            t.implement.c.id.label("implement_id"),
            t.implement.c.name,
            t.implement.c.kind,
            t.implement.c.unit,
        )
        .join(t.implement, t.implement.c.id == t.exercise_slot.c.implement_id)
        .order_by(t.exercise_slot.c.id)
    ):
        slots.setdefault(r.exercise_id, []).append(
            loads.Slot(
                r.name,
                loads.Implement(r.kind, r.unit, tuple(parts.get(r.implement_id, ()))),
                r.how_many,
            )
        )
    return slots
