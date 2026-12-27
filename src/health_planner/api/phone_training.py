"""The phone's training tab (requirements §9.9): the days around today in the snapshot, and four
calls that need the connection, since they compute, or reach Garmin."""

from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Annotated

import sqlalchemy as sa
from pydantic import BaseModel, ConfigDict, Field

from health_planner.api import training as api
from health_planner.domain import loads
from health_planner.domain.session_builder import Labels
from health_planner.service import adapt, garmin_days, progress, runs, training, training_week
from health_planner.service import today as now
from health_planner.service import watch as sessions
from health_planner.service.garmin import Watch
from health_planner.service.program import Program, read_program
from health_planner.service.writes import idempotent


class LoadOption(BaseModel):
    load: api.Load
    load_kg: float


class ExerciseOption(BaseModel):
    name: str
    per_side: bool
    loads: list[LoadOption] = Field(description="Everything it can carry, lightest first")


class OutlinedExercise(BaseModel):
    name: str
    regions: list[str]
    equipment: list[str]


class Outline(BaseModel):
    """A strength session without its loads: what a sore region or the rain would touch."""

    name: str
    exercises: list[OutlinedExercise]


class RunsHome(BaseModel):
    next: list[runs.RunPlan] = Field(description="The next of each kind, as of today")
    days: list[runs.RunDay] = Field(description="Yesterday, today and tomorrow")
    distance: runs.WeekDistance = Field(description="Of this week, from Monday")
    earlier: list[runs.RunDay] = Field(description="This week's days before yesterday")


class TrainingHome(BaseModel):
    days: list[api.TrainingDay] = Field(description="Yesterday, today and tomorrow")
    exercises: list[ExerciseOption]
    week: list[training_week.PlannedDay] = Field(description="Two weeks from this Monday")
    outlines: list[Outline]
    runs: RunsHome | None = Field(description="Null without heart-rate settings")
    earlier: list[api.TrainingDay] = Field(description="This week's days before yesterday")
    progress: progress.Progress
    advice: now.Advice = Field(description="What to do today, by how the user feels")
    usual: list[list[training_week.Session]] = Field(description="The usual week, Monday first")


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Propose(_Body):
    day: date
    session_type: str | None = None
    light: bool = False
    unavailable: list[str] = []
    sore: list[api.Region] = []
    changes: list[api.Change] = []


class Save(_Body):
    """Accepted: it is stored and goes to the watch. Without a proposal, what is stored for the
    day and did not reach the watch is sent."""

    key: str
    day: date
    proposal_id: int | None = None


class Read(_Body):
    day: date
    rir: list[api.SetNote] = []


class Confirm(_Body):
    key: str
    day: date
    activity_id: int
    answers: list[api.SetAnswer] = []
    rir: list[api.SetNote] = []


class SaveRun(_Body):
    """The run of the day, stored and sent to the watch."""

    day: date
    kind: runs.Kind
    name: str = Field(min_length=1, max_length=40, description="What the watch calls it")


class ReadRun(_Body):
    day: date


class ConfirmRun(_Body):
    day: date
    activity_id: int
    kind: runs.Kind | None = None
    one_off: bool = False


class Past(_Body):
    """A week that passed, or this one until today."""

    day: date = Field(description="Any day of the week")


class SaveUsual(_Body):
    """The usual week, whole. Days already changed by hand keep what they have."""

    days: list[Annotated[list[str], Field(max_length=4)]] = Field(min_length=7, max_length=7)


class Usual(BaseModel):
    usual: list[list[training_week.Session]]


def _outlines(program: Program, conn: sa.Connection) -> list[Outline]:
    return [
        Outline(
            name=name,
            exercises=[
                OutlinedExercise(name=v.name, regions=list(v.regions), equipment=list(v.equipment))
                for v in (track.start for track in tracks)
            ],
        )
        for name, tracks in training.templates(conn, program)
    ]


def _runs(conn: sa.Connection, today: date, monday: date) -> RunsHome | None:
    if not runs.has_limits(conn):
        return None
    kinds: tuple[runs.Kind, ...] = ("easy", "long", "intervals")
    days = [runs.run_day(conn, today + timedelta(i)) for i in (-1, 0, 1)]
    # Once today's run is in, the next one is what comes after it.
    as_of = today + timedelta(1) if days[1].done else today
    return RunsHome(
        next=[runs.propose(conn, k, as_of) for k in kinds],
        days=days,
        distance=runs.week_distance(conn, monday),
        earlier=[runs.run_day(conn, d) for d in _earlier(monday, today)],
    )


def _earlier(monday: date, today: date) -> list[date]:
    return [monday + timedelta(i) for i in range(today.weekday() - 1)]


def home(conn: sa.Connection, today: date) -> TrainingHome:
    program = read_program(conn, today)
    monday = today - timedelta(today.weekday())
    week = training_week.planned_days(conn, [monday + timedelta(i) for i in range(14)])
    ran = _runs(conn, today, monday)
    return TrainingHome(
        week=week,
        outlines=_outlines(program, conn),
        runs=ran,
        advice=now.advice(conn, program, today, week, ran),
        usual=training_week.usual_week(conn),
        days=[training.get_training_day(conn, today + timedelta(i)) for i in (-1, 0, 1)],
        earlier=[training.get_training_day(conn, d) for d in _earlier(monday, today)],
        progress=progress.progress(conn, program, today),
        exercises=[
            ExerciseOption(
                name=v.name,
                per_side=v.laterality == "unilateral",
                loads=[
                    LoadOption(load={k: list(x) for k, x in o.load.items()}, load_kg=round(o.kg, 2))
                    for o in loads.all_loads(v.domain.slots, v.domain.bodyweight)
                ],
            )
            for v in sorted(program.exercises.values(), key=lambda v: v.name.casefold())
            if not v.retired
        ],
    )


class PhoneTraining:
    def __init__(
        self,
        engine: sa.Engine,
        watch: Watch,
        labels: Labels,
        now: Callable[[], datetime],
        today: Callable[[], date],
        adapter: adapt.Adapter,
    ) -> None:
        self.adapter = adapter
        self.engine, self.watch, self.labels = engine, watch, labels
        self.now, self.today = now, today

    def answer(self, body: BaseModel) -> BaseModel:
        match body:
            case Propose():
                with self.engine.begin() as conn:
                    # What the user states of a set goes after, so that it counts over the light.
                    own = [c for c in body.changes if c.action == "override"]
                    others = [c for c in body.changes if c.action != "override"]
                    light = (
                        training.light_changes(conn, body.session_type, body.day, others)
                        if body.light
                        else []
                    )
                    return training.propose_session(
                        conn,
                        body.day,
                        body.session_type,
                        body.unavailable,
                        body.sore,
                        [*others, *light, *own],
                        self.now(),
                    )
            case adapt.Adapt():
                return self.adapter.adapt(body)
            case SaveUsual():
                with self.engine.begin() as conn:
                    training_week.save_usual(conn, body.days)
                    return Usual(usual=training_week.usual_week(conn))
            case Past():
                return garmin_days.past_week(
                    self.engine, self.watch, body.day, self.today(), self.now()
                )
            case SaveRun():
                return runs.save_and_send(
                    self.engine, self.watch, body.kind, body.day, body.name, self.now()
                )
            case ReadRun():
                return runs.read(self.engine, self.watch, body.day)
            case ConfirmRun():
                return runs.confirm(
                    self.engine, self.watch, body.day, body.activity_id, body.kind, body.one_off
                )
            case Save():
                return sessions.save_and_send(
                    self.engine,
                    self.watch,
                    self.labels,
                    body.day,
                    body.proposal_id,
                    body.key,
                    self.now(),
                    "phone_training_save",
                )
            case Read():
                return sessions.read_session(
                    self.engine, self.watch, body.day, body.rir, self.now()
                )
            case Confirm():
                return idempotent(
                    self.engine,
                    "phone_training_confirm",
                    body.key,
                    body.model_dump(mode="json"),
                    api.AnnotateResult,
                    lambda conn: sessions.confirm_mapping(
                        conn, body.day, body.activity_id, body.answers, body.rir, None, self.now()
                    ),
                )
        raise AssertionError(f"no handler for {type(body).__name__}")


CALLS: dict[str, type[BaseModel]] = {
    "propose": Propose,
    "save": Save,
    "read": Read,
    "confirm": Confirm,
    "save_run": SaveRun,
    "read_run": ReadRun,
    "confirm_run": ConfirmRun,
    "past": Past,
    "adapt": adapt.Adapt,
    "usual": SaveUsual,
}
RESULTS: dict[str, type[BaseModel]] = {
    "propose": api.Proposal,
    "save": api.SaveResult,
    "read": api.ReadResult,
    "confirm": api.AnnotateResult,
    "save_run": runs.RunSaved,
    "read_run": runs.RunRead,
    "confirm_run": runs.RunRead,
    "past": garmin_days.PastWeek,
    "adapt": adapt.Adapted,
    "usual": Usual,
}
