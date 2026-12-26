"""A Garmin where the user always does the last workout sent, and one set more without a name."""

from collections.abc import Sequence
from datetime import date
from typing import Any

from health_planner.domain.errors import DomainError
from health_planner.domain.session_builder import Repeat, Step, Work
from health_planner.service.garmin import Activity


class DoneWatch:
    def __init__(self) -> None:
        self.sent: dict[int, tuple[Sequence[Step], date]] = {}
        self.next_id = 900
        self.down = False

    def send(self, name: str, steps: Sequence[Step], day: date) -> int:
        if self.down:
            raise DomainError("garmin_unavailable", "Garmin did not answer; try later")
        workout_id = self.next_id
        self.next_id += 1
        self.sent[workout_id] = (steps, day)
        return workout_id

    def delete(self, workout_id: int) -> None:
        self.sent.pop(workout_id, None)

    def strength(self, first: date, last: date) -> list[Activity]:
        found = [(k, steps, day) for k, (steps, day) in self.sent.items() if first <= day <= last]
        if not found:
            return []
        workout_id, steps, day = found[-1]
        sets = [_done(x) for x in _in_order(steps)]
        extra = {"setType": "ACTIVE", "exercises": [], "repetitionCount": 12, "duration": 31.0}
        activity = {"exerciseSets": [*sets, extra]}
        return [Activity(workout_id * 10, f"{day} 18:00:00", (workout_id,), activity)]


def _in_order(steps: Sequence[Step]) -> list[Work]:
    out: list[Work] = []
    for step in steps:
        if isinstance(step, Repeat):
            out += _in_order(step.steps) * step.times
        elif isinstance(step, Work):
            out.append(step)
    return out


def _done(step: Work) -> dict[str, Any]:
    timed = step.end == "time"
    return {
        "setType": "ACTIVE",
        "exercises": [{"category": step.category, "name": step.name, "probability": 100.0}],
        "repetitionCount": None if timed else step.value,
        "duration": step.value if timed else 30.0,
        "weight": (step.weight_kg or 0) * 1000,
    }
