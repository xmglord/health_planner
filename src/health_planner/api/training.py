"""Inputs and outputs of the training tools (requirements §8.6)."""

from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, Field

SetType = Literal["working", "drop", "max_test", "warmup", "skill"]
Side = Literal["left", "right"]
Region = Literal[
    "neck",
    "shoulder_left",
    "shoulder_right",
    "elbow_left",
    "elbow_right",
    "wrist_left",
    "wrist_right",
    "grip",
    "core",
    "upper_back",
    "lower_back",
    "hip_left",
    "hip_right",
    "knee_left",
    "knee_right",
    "ankle_left",
    "ankle_right",
]

Load = Annotated[
    dict[str, list[str]],
    Field(description="Parts worn or held, by implement; {} is no load. Never kilograms"),
]
ExerciseName = Annotated[str, Field(description="The exercise as get_training_day names it")]


class Change(BaseModel):
    exercise: ExerciseName
    action: Literal["drop", "add", "replace", "hold", "release", "override"] = Field(
        description="hold repeats the last session until release; override changes only this day"
    )
    replacement: str | None = Field(default=None, description="With replace: the other exercise")
    targets: list[Annotated[int, Field(ge=1, le=600)]] | None = Field(
        default=None,
        max_length=10,
        description="With override: repetitions or seconds of each set, as the user stated them",
    )
    load: Load | None = Field(default=None, description="With override: the user's load")
    reason: str = Field(min_length=1, max_length=300)


class Request(BaseModel):
    """What a session was computed from, so it can be computed again."""

    session_type: str
    unavailable: list[str] = []
    sore: list[Region] = []
    changes: list[Change] = []


class LastTime(BaseModel):
    day: date
    exercise: str
    values: list[float | None] = Field(
        description="Repetitions or seconds per set, the weaker side; null when a set was not done"
    )
    load: Load
    load_kg: float


class Line(BaseModel):
    """One exercise of a session, as the user will read it."""

    position: int = Field(description="Lines of one position are the segments of a drop set")
    segment: int | None
    exercise: str
    track: str = Field(description="What progresses; its history is this line's")
    set_type: SetType
    measure: Literal["reps", "seconds"]
    per_side: bool = Field(description="Each set is done once per side")
    outcome: str = Field(description="What the rule did, such as progress_reps or progress_load")
    flags: list[str]
    kind: Literal["regular", "hold", "override", "deload"]
    targets: list[float] = Field(description="Repetitions or seconds, one per set")
    load: Load
    load_kg: float
    last_time: LastTime | None
    marks: list[str] = Field(
        description="needs:<implement> when it is unavailable, loads:<region> when it is sore. "
        "The exercise stays; ask the user what to do with it"
    )
    override_reason: str | None
    station: str | None
    transition_note: str | None
    note: str | None
    setup_note: str | None


class Proposal(BaseModel):
    proposal_id: int = Field(description="Give it to save_session once the user accepts")
    day: date
    session_type: str
    exercises: list[Line]


class OutdatedLine(BaseModel):
    exercise: str
    now: Line | None = Field(description="What the rules give today; null when it is gone")


class PlannedSession(BaseModel):
    id: int
    session_type: str
    status: Literal["saved", "done"]
    exercises: list[Line]
    on_watch: bool
    outdated: list[OutdatedLine] = Field(
        description="What would change if it were proposed again. Replace it only if the user "
        "accepts"
    )


class SetDone(BaseModel):
    number: int
    side: Side | None
    value: float
    target: float | None = Field(description="null for a set beyond the plan")
    load: Load
    load_kg: float
    rir: float | None
    note: str | None


class Next(BaseModel):
    outcome: str
    flags: list[str]
    exercise: str
    targets: list[float]
    load: Load
    load_kg: float


class ExerciseDone(BaseModel):
    exercise: str
    track: str
    set_type: SetType
    measure: Literal["reps", "seconds"]
    sets: list[SetDone]
    next: Next = Field(description="What the rules will ask next time")


class SessionDone(BaseModel):
    id: int
    day: date
    session_type: str | None
    exercises: list[ExerciseDone]
    not_done: list[str] = Field(description="Planned exercises with no set logged")
    missing_rir: list[str] = Field(description="Exercises with working sets without RIR: ask once")
    note: str | None


class Hold(BaseModel):
    exercise: str
    from_day: date
    reason: str


class TrainingDay(BaseModel):
    day: date
    suggested_session: str | None = Field(description="From the week; it forces nothing")
    suggested_light: bool = Field(
        default=False, description="Fewer sets and no load, and it moves no progression"
    )
    session_types: list[str]
    planned: list[PlannedSession]
    done: list[SessionDone]
    holds: list[Hold]


class SetIn(BaseModel):
    value: float = Field(gt=0, le=3600, description="Repetitions or seconds done")
    side: Side | None = Field(default=None, description="Omit when both sides did the same")
    rir: float | None = Field(default=None, ge=0, le=10)
    load: Load | None = Field(default=None, description="Only when it differs from the exercise's")
    note: str | None = Field(default=None, max_length=300)


class ExerciseLog(BaseModel):
    exercise: ExerciseName
    sets: list[SetIn] = Field(
        default=[], max_length=20, description="Empty with as_prescribed: done exactly as planned"
    )
    as_prescribed: bool = False
    load: Load | None = Field(default=None, description="Omit when it was the planned load")
    one_off: bool = Field(
        default=False, description="Deliberately different that day: progression ignores it"
    )


class SetNote(BaseModel):
    exercise: ExerciseName
    number: int = Field(ge=1, description="The set as the user counts it, from 1")
    side: Side | None = Field(default=None, description="Omit for both sides")
    rir: float | None = Field(default=None, ge=0, le=10)
    value: float | None = Field(default=None, gt=0, le=3600)
    load: Load | None = None
    note: str | None = Field(default=None, max_length=300)


class AnnotateResult(BaseModel):
    """annotate_sets."""

    session: SessionDone
    not_placed: list[SetNote] = Field(description="Notes that fit no set: ask the user")


# The watch ----------------------------------------------------------------------------------------


class WatchSet(BaseModel):
    """A set read from the watch, and the planned one it looks like."""

    index: int = Field(description="Its number in the activity; confirm_mapping names it so")
    watch_name: str | None = Field(
        description="Only a name the planned workout gave; the watch's guesses are left out"
    )
    reps: float | None
    seconds: float | None
    watch_kg: float
    exercise: str | None = Field(description="Proposed, by its place in the plan; null: ask")
    number: int | None
    side: Side | None
    target: float | None
    questions: list[Literal["which_exercise", "other_name", "which_load", "how_many"]] = Field(
        description="What only the user can say about it"
    )
    load_options: list[Load] = Field(description="With which_load: what could weigh that")


class WatchReading(BaseModel):
    activity_id: int
    started_at: str
    planned_session_id: int | None
    ran_plan: bool = Field(description="It was recorded from the workout sent to the watch")
    stored: SessionDone | None = Field(
        description="Stored without asking: it ran the plan and everything fits. Null: show the "
        "sets to the user and store them with confirm_mapping"
    )
    sets: list[WatchSet]
    missing: list[str] = Field(description="Planned sets with none on the watch")
    not_placed: list[SetNote] = Field(description="RIR notes that fit no set")


class ReadResult(BaseModel):
    readings: list[WatchReading] = Field(description="Empty: nothing new on Garmin for that day")


class SetAnswer(BaseModel):
    index: int
    discard: bool = Field(default=False, description="It was not a set")
    exercise: str | None = Field(default=None, description="What it was, as the user says")
    side: Side | None = None
    value: float | None = Field(default=None, gt=0, le=3600)
    load: Load | None = None


class SaveResult(BaseModel):
    training_day: TrainingDay
    on_watch: bool = Field(description="The workout is on Garmin for its day")
    watch_problem: str | None = Field(
        description="Why it is not on the watch; the plan is stored anyway"
    )
