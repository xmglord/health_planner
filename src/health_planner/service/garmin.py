"""The only code that talks to Garmin (ADR 0008): workouts to the watch, sets back from it.

It never logs in: it loads the tokens of a login made elsewhere and refreshes them. When Garmin
says no (401, 429 or a refresh that fails) it stops calling until the tokens are seeded again, or
for two days after a 429, since insisting is what gets an account blocked.
"""

import logging
import os
from collections.abc import Callable, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from time import time
from typing import Any, Literal, Protocol

from health_planner.domain.errors import DomainError
from health_planner.domain.run_steps import Beat, Lap, RunRepeat, RunStep, Steps
from health_planner.domain.session_builder import Repeat, Rest, Step, Transition, Work

log = logging.getLogger("health_planner.garmin")

STRENGTH = {"sportTypeId": 5, "sportTypeKey": "strength_training"}
BLOCK_S = 48 * 3600
GRAMS = 1000


@dataclass(frozen=True)
class Activity:
    id: int
    started_at: str  # the watch's local time, as Garmin gives it
    workout_ids: tuple[int, ...]  # the workouts it was recorded from
    sets: dict[str, Any]  # as Garmin returned them


@dataclass(frozen=True)
class RunActivity:
    id: int
    started_at: str
    workout_ids: tuple[int, ...]
    distance_m: float
    duration_s: float
    avg_hr: int | None
    max_hr: int | None
    laps: tuple[Lap, ...]
    beats: tuple[Beat, ...]


@dataclass(frozen=True)
class Summary:
    """An activity as a whole, of any sport."""

    id: int
    started_at: str
    kind: Literal["strength", "run", "walk", "other"]
    name: str
    duration_s: float
    distance_m: float
    kcal: int | None
    avg_hr: int | None
    max_hr: int | None


class Watch(Protocol):
    def send(self, name: str, steps: Sequence[Step], day: date) -> int:
        """Upload a workout and put it on its day. Returns its id."""
        ...

    def delete(self, workout_id: int) -> None: ...

    def strength(self, first: date, last: date) -> list[Activity]:
        """The strength activities between two days, oldest first."""
        ...

    def send_run(self, name: str, steps: Steps, day: date, seconds: float | None) -> int: ...

    def activities(self, first: date, last: date) -> list[Summary]:
        """Everything recorded between two days, oldest first. One call, however many there are."""
        ...

    def runs(self, first: date, last: date) -> list[RunActivity]:
        """The runs between two days, oldest first, with their laps and heart rate."""
        ...


class NoWatch:
    """No tokens were given to this server."""

    def _no(self) -> DomainError:
        return DomainError("garmin_unavailable", "this server is not connected to Garmin")

    def send(self, name: str, steps: Sequence[Step], day: date) -> int:
        raise self._no()

    def delete(self, workout_id: int) -> None:
        raise self._no()

    def strength(self, first: date, last: date) -> list[Activity]:
        raise self._no()

    def send_run(self, name: str, steps: Steps, day: date, seconds: float | None) -> int:
        raise self._no()

    def runs(self, first: date, last: date) -> list[RunActivity]:
        raise self._no()

    def activities(self, first: date, last: date) -> list[Summary]:
        raise self._no()


def seed_tokens(path: str, seed: str | None) -> None:
    """Keep the tokens of a secret on the volume, once: they change with every refresh."""
    file = Path(path)
    if not seed or file.exists():
        return
    with os.fdopen(os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        f.write(seed)


def payload(name: str, steps: Sequence[Step]) -> Any:
    """The workout as the client's typed model. Numbering runs through the nested steps."""
    from garminconnect import workout as w

    order = 0

    def number() -> int:
        nonlocal order
        order += 1
        return order

    def rest(end: dict[str, Any], value: float | None) -> Any:
        return w.ExecutableStep(
            stepOrder=number(),
            stepType={"stepTypeId": w.StepType.REST, "stepTypeKey": "rest", "displayOrder": 5},
            endCondition=end,
            endConditionValue=value,
            targetType={
                "workoutTargetTypeId": w.TargetType.NO_TARGET,
                "workoutTargetTypeKey": "no.target",
                "displayOrder": 1,
            },
        )

    lap = {
        "conditionTypeId": w.ConditionType.LAP_BUTTON,
        "conditionTypeKey": "lap.button",
        "displayOrder": 1,
        "displayable": True,
    }
    timed = {
        "conditionTypeId": w.ConditionType.TIME,
        "conditionTypeKey": "time",
        "displayOrder": 2,
        "displayable": True,
    }

    def one(step: Step) -> Any:
        match step:
            case Repeat(times, inside):
                at = number()
                return w.create_repeat_group(times, [one(s) for s in inside], at)
            case Transition(seconds):
                return rest(timed, float(seconds))
            case Rest():
                return rest(lap, None)
            case Work():
                kind = (
                    w.create_strength_timed_step
                    if step.end == "time"
                    else w.create_strength_exercise_step
                )
                made = kind(
                    step.category,
                    number(),
                    int(step.value or 1),
                    exercise_name=step.name or "",
                    weight_kg=step.weight_kg,
                    description=step.description or None,
                )
                if step.end == "lap":
                    made.endCondition = lap
                    made.endConditionValue = None
                return made

    segment = w.WorkoutSegment(
        segmentOrder=1, sportType=STRENGTH, workoutSteps=[one(s) for s in steps]
    )
    return w.StrengthWorkout(workoutName=name, estimatedDurationInSecs=0, workoutSegments=[segment])


def run_payload(name: str, steps: Steps, seconds: float | None = None) -> Any:
    """A run as the client's typed model, with every range in bpm and about how long it takes."""
    from garminconnect import workout as w

    roles = {
        "warmup": (w.StepType.WARMUP, "warmup", 1),
        "main": (w.StepType.INTERVAL, "interval", 3),
        "work": (w.StepType.INTERVAL, "interval", 3),
        "recovery": (w.StepType.RECOVERY, "recovery", 4),
        "cooldown": (w.StepType.COOLDOWN, "cooldown", 2),
    }
    order = 0

    def number() -> int:
        nonlocal order
        order += 1
        return order

    def one(s: RunStep) -> Any:
        type_id, key, shown = roles[s.role]
        by_time = s.seconds is not None
        step = w.ExecutableStep(
            stepOrder=number(),
            stepType={"stepTypeId": type_id, "stepTypeKey": key, "displayOrder": shown},
            endCondition={
                "conditionTypeId": w.ConditionType.TIME if by_time else w.ConditionType.DISTANCE,
                "conditionTypeKey": "time" if by_time else "distance",
                "displayOrder": 2 if by_time else 3,
                "displayable": True,
            },
            endConditionValue=float(s.seconds if s.seconds is not None else s.metres or 0),
            targetType={
                "workoutTargetTypeId": w.TargetType.NO_TARGET,
                "workoutTargetTypeKey": "no.target",
                "displayOrder": 1,
            },
        )
        if s.low is not None and s.high is not None:
            step.targetType = {
                "workoutTargetTypeId": w.TargetType.HEART_RATE_ZONE,
                "workoutTargetTypeKey": "heart.rate.zone",
                "displayOrder": 1,
            }
            step.targetValueOne = float(s.low)
            step.targetValueTwo = float(s.high)
        return step

    built: list[Any] = []
    for s in steps:
        if isinstance(s, RunRepeat):
            at = number()
            built.append(w.create_repeat_group(s.times, [one(x) for x in s.steps], at))
        else:
            built.append(one(s))
    running = {"sportTypeId": 1, "sportTypeKey": "running", "displayOrder": 1}
    segment = w.WorkoutSegment(segmentOrder=1, sportType=running, workoutSteps=built)
    return w.RunningWorkout(
        workoutName=name,
        estimatedDurationInSecs=round(seconds or 0),
        workoutSegments=[segment],
    )


def beats_of(details: dict[str, Any]) -> tuple[Beat, ...]:
    """The heart rate second by second, out of a table whose columns are named beside it."""
    columns = {
        d["key"]: d["metricsIndex"]
        for d in details.get("metricDescriptors") or []
        if "key" in d and "metricsIndex" in d
    }
    at, rate = columns.get("sumElapsedDuration"), columns.get("directHeartRate")
    if at is None or rate is None:
        return ()
    rows = [r.get("metrics") or [] for r in details.get("activityDetailMetrics") or []]
    return tuple(
        Beat(float(m[at]), int(m[rate]))
        for m in rows
        if len(m) > max(at, rate) and m[at] is not None and m[rate]
    )


def _push(api: Any, workout_id: int) -> None:
    """Leave it waiting for the watch that synced last, as "send to device" does in Garmin's app:
    its place in the calendar did not always bring it. The workout is on Garmin already, so when
    this fails it can still be sent by hand."""
    import garminconnect as g

    try:
        api.push_workout_to_device(workout_id)
    except (
        g.GarminConnectConnectionError,
        g.GarminConnectAuthenticationError,
        g.GarminConnectTooManyRequestsError,
        OSError,
        KeyError,
        TypeError,
        ValueError,
    ) as e:  # a refusal too: the next call meets it again, and raising here would send it twice
        log.warning('{"event": "garmin_push_failed", "error": "%s"}', type(e).__name__)


class GarminWatch:
    def __init__(self, tokens: str, clock: Callable[[], float] = time) -> None:
        self.tokens = Path(tokens)
        self.blocked = Path(f"{tokens}.blocked")
        self.clock = clock

    def _refuse_if_blocked(self) -> None:
        if not self.tokens.exists():
            raise DomainError(
                "garmin_unavailable", "Garmin has no login on this server; seed its tokens"
            )
        if not self.blocked.exists():
            return
        why, since = self.blocked.read_text().split()
        if self.tokens.stat().st_mtime > float(since) or (
            why == "429" and self.clock() - float(since) > BLOCK_S
        ):
            self.blocked.unlink()  # seeded again, or it has waited long enough
            return
        raise DomainError(
            "garmin_unavailable",
            "Garmin asked to stop calling; it is tried again two days later"
            if why == "429"
            else "Garmin's login ended: log in again on the computer and seed the tokens",
        )

    def _call[T](self, use: Callable[[Any], T]) -> T:
        import garminconnect as g

        self._refuse_if_blocked()
        try:
            api = g.Garmin(retry_attempts=1)
            api.login(str(self.tokens))
            return use(api)
        except (g.GarminConnectAuthenticationError, g.GarminConnectTooManyRequestsError) as e:
            why = "429" if isinstance(e, g.GarminConnectTooManyRequestsError) else "401"
            self.blocked.write_text(f"{why} {self.clock()}")
            log.warning('{"event": "garmin_blocked", "why": "%s"}', why)
            raise DomainError(
                "garmin_unavailable",
                "Garmin asked to stop calling; it is tried again two days later"
                if why == "429"
                else "Garmin's login ended: log in again on the computer and seed the tokens",
            ) from e
        except (g.GarminConnectConnectionError, OSError) as e:
            log.warning('{"event": "garmin_failed", "error": "%s"}', type(e).__name__)
            raise DomainError("garmin_unavailable", "Garmin did not answer; try later") from e

    def send(self, name: str, steps: Sequence[Step], day: date) -> int:
        def use(api: Any) -> int:
            workout_id = int(api.upload_strength_workout(payload(name, steps))["workoutId"])
            api.schedule_workout(workout_id, day.isoformat())
            _push(api, workout_id)
            return workout_id

        return self._call(use)

    def delete(self, workout_id: int) -> None:
        import garminconnect as g

        def use(api: Any) -> None:
            with suppress(g.GarminConnectNotFoundError):  # deleted by hand
                api.delete_workout(workout_id)

        self._call(use)

    def strength(self, first: date, last: date) -> list[Activity]:
        def use(api: Any) -> list[Activity]:
            found = api.get_activities_by_date(first.isoformat(), last.isoformat(), sortorder="asc")
            return [
                Activity(
                    id=int(a["activityId"]),
                    started_at=str(a["startTimeLocal"]),
                    workout_ids=tuple(
                        int(x["workoutId"])
                        for x in api.get_activity_workouts(a["activityId"]) or []
                        if x.get("workoutId")
                    ),
                    sets=api.get_activity_exercise_sets(a["activityId"]) or {},
                )
                for a in found
                if (a.get("activityType") or {}).get("typeKey") == "strength_training"
            ]

        return self._call(use)

    def send_run(self, name: str, steps: Steps, day: date, seconds: float | None) -> int:
        def use(api: Any) -> int:
            workout_id = int(
                api.upload_running_workout(run_payload(name, steps, seconds))["workoutId"]
            )
            api.schedule_workout(workout_id, day.isoformat())
            _push(api, workout_id)
            return workout_id

        return self._call(use)

    def runs(self, first: date, last: date) -> list[RunActivity]:
        def use(api: Any) -> list[RunActivity]:
            found = api.get_activities_by_date(first.isoformat(), last.isoformat(), sortorder="asc")
            return [
                _run(api, a)
                for a in found
                if "running" in ((a.get("activityType") or {}).get("typeKey") or "")
            ]

        return self._call(use)

    def activities(self, first: date, last: date) -> list[Summary]:
        return self._call(
            lambda api: [
                summary(a)
                for a in api.get_activities_by_date(
                    first.isoformat(), last.isoformat(), sortorder="asc"
                )
            ]
        )


def summary(a: dict[str, Any]) -> Summary:
    sport = (a.get("activityType") or {}).get("typeKey") or ""

    def whole(key: str) -> int | None:
        return round(a[key]) if a.get(key) else None

    return Summary(
        id=int(a["activityId"]),
        started_at=str(a["startTimeLocal"]),
        kind="strength"
        if sport == "strength_training"
        else "run"
        if "running" in sport
        else "walk"
        if "walking" in sport or sport == "hiking"
        else "other",
        name=str(a.get("activityName") or sport),
        duration_s=float(a.get("duration") or 0),
        distance_m=float(a.get("distance") or 0),
        kcal=whole("calories"),
        avg_hr=whole("averageHR"),
        max_hr=whole("maxHR"),
    )


def _run(api: Any, a: dict[str, Any]) -> RunActivity:
    activity_id = a["activityId"]
    laps = (api.get_activity_splits(activity_id) or {}).get("lapDTOs") or []
    workouts = api.get_activity_workouts(activity_id) or []
    details = api.get_activity_details(activity_id, maxchart=4000) or {}
    return RunActivity(
        id=int(activity_id),
        started_at=str(a["startTimeLocal"]),
        workout_ids=tuple(int(x["workoutId"]) for x in workouts if x.get("workoutId")),
        distance_m=float(a.get("distance") or 0),
        duration_s=float(a.get("duration") or 0),
        avg_hr=round(a["averageHR"]) if a.get("averageHR") else None,
        max_hr=round(a["maxHR"]) if a.get("maxHR") else None,
        laps=tuple(
            Lap(x.get("wktStepIndex"), float(x.get("duration") or 0), float(x.get("distance") or 0))
            for x in laps
        ),
        beats=beats_of(details),
    )
