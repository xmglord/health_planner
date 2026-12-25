"""A planned strength session as watch steps (requirements §8.4, R8.14-R8.15; ADR 0008 decision 5).

The specification is `build_session` in test_vectors/reference_training.py; this module passes
the `training_session` suite. The steps are neutral: the Garmin adapter turns them into the
client's payload.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import groupby
from typing import Literal

from health_planner.domain.errors import DomainError
from health_planner.domain.loads import watch_kg

TRANSITION_S = 5

Side = Literal["left", "right"]


@dataclass(frozen=True)
class Labels:
    """The words a step's note uses, in the user's language."""

    left: str
    right: str
    segment: str


@dataclass(frozen=True)
class Named:
    """How the watch calls an exercise."""

    name: str
    garmin_category: str
    garmin_name: str | None
    garmin_weighted_name: str | None = None


@dataclass(frozen=True)
class PlannedSet:
    round: int
    target: float | None  # None for a skill attempt
    side: Side | None = None
    segment: int | None = None
    load_kg: float = 0.0
    load_label: str | None = None
    named: Named | None = None  # a drop set's segment that is another exercise


@dataclass(frozen=True)
class PlannedExercise:
    name: str
    garmin_category: str
    garmin_name: str | None  # None: the generic category, with the name in the note
    measure: Literal["reps", "seconds"]
    set_type: Literal["working", "drop", "max_test", "warmup", "skill"]
    sets: tuple[PlannedSet, ...]
    garmin_weighted_name: str | None = None
    tempo: str | None = None
    note: str | None = None
    setup_note: str | None = None


@dataclass(frozen=True)
class Work:
    category: str
    name: str | None
    weight_kg: float | None
    description: str
    end: Literal["reps", "time", "lap"]
    value: float | None


@dataclass(frozen=True)
class Transition:
    seconds: int = TRANSITION_S


@dataclass(frozen=True)
class Rest:
    """Open: it ends on the lap button."""


@dataclass(frozen=True)
class Repeat:
    times: int
    steps: tuple[Work | Transition | Rest, ...]


Simple = Work | Transition | Rest
Step = Simple | Repeat


def build_session(exercises: Sequence[PlannedExercise], labels: Labels) -> list[Step]:
    steps: list[Step] = []
    for e in exercises:
        if not e.sets:
            raise DomainError("invalid_argument", f"{e.name} has no sets")
        numbers = sorted({s.round for s in e.sets})
        rounds = [_round(e, [s for s in e.sets if s.round == n], labels) for n in numbers]
        for same, group in groupby(rounds):
            times = len(list(group))
            steps += [Repeat(times, same)] if times > 1 else same
    return steps


def _round(e: PlannedExercise, sets: Sequence[PlannedSet], labels: Labels) -> tuple[Simple, ...]:
    steps: list[Simple] = []
    for i, s in enumerate(sets):
        if e.measure == "seconds" and e.set_type != "skill":
            steps.append(Transition())
        steps.append(_work(e, s, labels, opens_round=i == 0))
        if s.segment is None or i == len(sets) - 1:  # a drop set rests after its last segment
            steps.append(Rest())
    return tuple(steps)


def _work(e: PlannedExercise, s: PlannedSet, labels: Labels, *, opens_round: bool) -> Work:
    kg = watch_kg(s.load_kg)
    end: Literal["reps", "time", "lap"] = "time" if e.measure == "seconds" else "reps"
    if e.set_type == "skill":
        end = "lap"
    n = s.named or e
    return Work(
        category=n.garmin_category,
        name=(n.garmin_weighted_name if kg > 0 else None) or n.garmin_name,
        weight_kg=kg if kg > 0 else None,
        description=_note(e, s, labels, opens_round),
        end=end,
        value=None if end == "lap" else s.target,
    )


def _note(e: PlannedExercise, s: PlannedSet, labels: Labels, opens_round: bool) -> str:
    side = {"left": labels.left, "right": labels.right}[s.side] if s.side else None
    n = s.named or e
    parts = (
        n.name if n.garmin_name is None else None,
        f"{labels.segment} {s.segment}" if s.segment is not None else None,
        side,
        s.load_label,
        e.tempo,
        e.note,
        e.setup_note if opens_round else None,
    )
    return "; ".join(x for x in parts if x)
