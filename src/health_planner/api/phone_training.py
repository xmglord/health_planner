"""The phone's training tab (requirements §9.9): the days around today in the snapshot, and four
calls that need the connection, since they compute, or reach Garmin."""

from collections.abc import Callable
from datetime import date, datetime, timedelta

import sqlalchemy as sa
from pydantic import BaseModel, ConfigDict, Field

from health_planner.api import training as api
from health_planner.domain import loads
from health_planner.domain.session_builder import Labels
from health_planner.service import training
from health_planner.service import watch as sessions
from health_planner.service.garmin import Watch
from health_planner.service.program import read_program
from health_planner.service.writes import idempotent


class LoadOption(BaseModel):
    load: api.Load
    load_kg: float


class ExerciseOption(BaseModel):
    name: str
    per_side: bool
    loads: list[LoadOption] = Field(description="Everything it can carry, lightest first")


class TrainingHome(BaseModel):
    days: list[api.TrainingDay] = Field(description="Yesterday, today and tomorrow")
    exercises: list[ExerciseOption]


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Propose(_Body):
    day: date
    session_type: str | None = None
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


def home(conn: sa.Connection, today: date) -> TrainingHome:
    program = read_program(conn, today)
    return TrainingHome(
        days=[training.get_training_day(conn, today + timedelta(i)) for i in (-1, 0, 1)],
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
        self, engine: sa.Engine, watch: Watch, labels: Labels, now: Callable[[], datetime]
    ) -> None:
        self.engine, self.watch, self.labels, self.now = engine, watch, labels, now

    def answer(self, body: BaseModel) -> BaseModel:
        match body:
            case Propose():
                with self.engine.begin() as conn:
                    return training.propose_session(
                        conn, body.day, body.session_type, [], [], body.changes, self.now()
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
}
RESULTS: dict[str, type[BaseModel]] = {
    "propose": api.Proposal,
    "save": api.SaveResult,
    "read": api.ReadResult,
    "confirm": api.AnnotateResult,
}
