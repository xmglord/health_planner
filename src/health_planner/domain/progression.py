"""The next session of a strength exercise (requirements §8.3, R8.5-R8.13; ADR 0007 as amended).

The specification is `next_prescription` and `drop_set_prescription` in
test_vectors/reference_training.py; this module passes the `training_progression` suite. It reads
past sessions and parameters and returns a prescription; it knows nothing of storage or Garmin.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date
from typing import Literal

from health_planner.domain import loads
from health_planner.domain.errors import DomainError
from health_planner.domain.loads import EPSILON, Load, Slot

DELOAD_LOAD = 0.90
DELOAD_SETS = 0.5
DELOAD_DAYS = 7
CARRIED_LOAD = 0.5  # what a harder variation keeps of the load worn on the one before it

Rule = Literal["double_progression", "ladder", "none"]
Kind = Literal["regular", "hold", "override", "deload"]
Outcome = Literal[
    "first_time",
    "progress_reps",
    "progress_load",
    "advance",
    "hold",
    "revert",
    "step_back",
    "deload",
    "none",
]
Flag = Literal["large_step", "exhausted", "waits_for_segments"]
SHARED: frozenset[Outcome] = frozenset({"progress_load", "deload", "revert"})


@dataclass(frozen=True)
class Exercise:
    key: str
    measure: Literal["reps", "seconds"]
    r_min: int
    r_max: int
    slots: tuple[Slot, ...] = ()
    bodyweight: bool = True
    big_jump: bool = False  # much harder than the variation before it: starts without load

    @property
    def step(self) -> int:
        return 5 if self.measure == "seconds" else 1

    def kg(self, load: Load) -> float:
        return loads.total_kg(self.slots, load)


@dataclass(frozen=True)
class Params:
    """ADR 0007 decision 8: stored with each prescription. Margins are in steps of progress."""

    p: float = 0.05
    sessions_to_advance: int = 2
    revert_margin: int = 2
    jump_margin: int = 2
    stall_exposures: int = 3
    working_sets: int = 3
    max_sets: int = 6  # sets done beyond the plan can raise it this far


@dataclass(frozen=True)
class DoneSet:
    round: int
    value: float
    load: Load | None = None  # only when it differs from the session's


@dataclass(frozen=True)
class Exposure:
    """One past session of an exercise. Both sides of a round are two sets of that round."""

    day: date
    exercise: Exercise
    kind: Kind
    load: Load
    sets: tuple[DoneSet, ...]
    targets: tuple[float, ...] = ()

    @property
    def kg(self) -> float:
        return self.exercise.kg(self.load)

    @property
    def last_round(self) -> int:
        return max((s.round for s in self.sets), default=0)

    def rounds(self, working_sets: int) -> list[float | None]:
        """The weaker side of each round; None when undone or done lighter than prescribed."""
        values: list[float | None] = []
        for n in range(1, working_sets + 1):
            sides = [s for s in self.sets if s.round == n]
            lighter = any(
                s.load is not None and self.exercise.kg(s.load) < self.kg - EPSILON for s in sides
            )
            values.append(min(s.value for s in sides) if sides and not lighter else None)
        return values


@dataclass(frozen=True)
class History:
    rule: Rule
    ladder: tuple[Exercise, ...]  # easiest first; one entry when there is no ladder
    params: Params
    exposures: tuple[Exposure, ...]  # in date order
    held: bool = False
    start: tuple[Exercise, Load] | None = None
    body_kg: float | None = None  # the trend weight; None makes load steps stricter (R8.3)


@dataclass(frozen=True)
class Prescription:
    outcome: Outcome
    exercise: Exercise
    load: Load
    targets: tuple[float, ...]
    flags: tuple[Flag, ...] = ()

    @property
    def load_kg(self) -> float:
        return self.exercise.kg(self.load)


def _all_reach(values: Sequence[float | None], bound: float) -> bool:
    return all(v is not None and v >= bound for v in values)


def _mean(values: Sequence[float | None]) -> float:
    done = [v for v in values if v is not None]
    return sum(done) / len(done) if done else 0.0


class _Ladder:
    """The sessions that count, read against the ladder they belong to."""

    def __init__(self, h: History) -> None:
        self.h = h
        self.asked: dict[int, int] = {}  # sets asked of each past session, by identity
        self.next_sets: dict[str, int] = {}
        self._count_sets()
        self.base = [x for x in h.exposures if x.kind in ("regular", "hold")]
        self.regular = [x for x in h.exposures if x.kind == "regular"]

    def _count_sets(self) -> None:
        """More sets than asked in enough regular sessions in a row add one, up to max_sets. A
        session is judged on what it was asked for, so a weak extra set costs nothing (R8.13a)."""
        q = self.h.params
        streaks: dict[str, int] = {}
        for x in self.h.exposures:
            key = x.exercise.key
            n = self.sets_for(x.exercise)
            self.asked[id(x)] = n
            if x.kind != "regular":
                continue
            valid = sum(v is not None for v in x.rounds(x.last_round))
            streaks[key] = streaks.get(key, 0) + 1 if valid > n else 0
            if streaks[key] == q.sessions_to_advance:
                self.next_sets[key] = max(n, min(n + 1, q.max_sets))
                streaks[key] = 0

    def sets_for(self, exercise: Exercise) -> int:
        return self.next_sets.get(exercise.key, self.h.params.working_sets)

    def judged(self, x: Exposure) -> list[float | None]:
        return x.rounds(self.asked[id(x)])

    def rung(self, exercise: Exercise) -> int:
        return next(i for i, e in enumerate(self.h.ladder) if e.key == exercise.key)

    def measure(self, x: Exposure) -> tuple[int, float, float]:
        """The key measure a stall is judged on: variation, then load, then the repetitions of
        every set done, the ones beyond the plan included (R8.11)."""
        return (self.rung(x.exercise), x.kg, sum(v or 0.0 for v in x.rounds(x.last_round)))

    def repeated(
        self, outcome: Outcome, exercise: Exercise, load: Load, value: int, *flags: Flag
    ) -> Prescription:
        return Prescription(
            outcome, exercise, load, (float(value),) * self.sets_for(exercise), flags
        )


def next_prescription(h: History, day: date) -> Prescription:
    loads.check_step(h.params.p)
    keys = {e.key for e in h.ladder}
    if any(x.exercise.key not in keys for x in h.exposures):
        raise DomainError("invalid_argument", "a session of an exercise outside the ladder")
    s = _Ladder(h)
    if not s.base:
        exercise, load = h.start or (h.ladder[0], {})
        return s.repeated("first_time", exercise, load, exercise.r_min)
    last = s.base[-1]
    if h.rule == "none" or h.held:
        done = tuple(v for v in s.judged(last) if v is not None)
        same = last.targets or done or (float(last.exercise.r_min),) * s.sets_for(last.exercise)
        return Prescription("hold" if h.rule != "none" else "none", last.exercise, last.load, same)
    if _in_deload_week(h, last, day):
        return _deload(s, last)
    if last.kind == "regular":
        easier = _revert(s, last) or _step_back(s, last)
        if easier is not None:
            return easier
    return _advance_or_add(s, last)


def _in_deload_week(h: History, last: Exposure, day: date) -> bool:
    later = h.exposures[h.exposures.index(last) + 1 :]
    first = next((x.day for x in later if x.kind == "deload"), None)
    return first is not None and (day - first).days < DELOAD_DAYS


def _deload(s: _Ladder, last: Exposure) -> Prescription:
    e = last.exercise
    values = last.rounds(math.ceil(s.sets_for(e) * DELOAD_SETS))
    targets = tuple(float(e.r_min) if v is None else v for v in values)
    return Prescription(
        "deload", e, loads.lighter_load(e.slots, e.bodyweight, last.load, DELOAD_LOAD), targets
    )


def _revert(s: _Ladder, last: Exposure) -> Prescription | None:
    """The first session after a harder variation or a large step fell far short (R8.9)."""
    if len(s.base) < 2:
        return None
    before = s.base[-2]
    e, climbed = last.exercise, s.rung(last.exercise) - s.rung(before.exercise)
    body_kg = s.h.body_kg if e.bodyweight else None
    if climbed < 0 or (climbed == 0 and not loads.is_large(before.kg, last.kg, body_kg)):
        return None
    if _mean(s.judged(last)) >= e.r_min - s.h.params.revert_margin * e.step:
        return None
    return s.repeated("revert", before.exercise, before.load, before.exercise.r_max)


def _step_back(s: _Ladder, last: Exposure) -> Prescription | None:
    """Two sessions in a row under the range on one variation (R8.10)."""
    rung = s.rung(last.exercise)
    pair = s.regular[-2:]
    if s.h.rule != "ladder" or rung == 0 or len(pair) < 2:
        return None
    if any(
        x.exercise.key != last.exercise.key or _mean(s.judged(x)) >= x.exercise.r_min for x in pair
    ):
        return None
    easier = s.h.ladder[rung - 1]
    worn: Load = next((x.load for x in reversed(s.base) if x.exercise.key == easier.key), {})
    return s.repeated("step_back", easier, worn, easier.r_max)


def _advance_or_add(s: _Ladder, last: Exposure) -> Prescription:
    e, q = last.exercise, s.h.params
    values = s.judged(last)
    up = loads.next_load(e.slots, e.bodyweight, last.load, q.p, s.h.body_kg)
    cap = e.r_max + (q.jump_margin * e.step if up is not None and up.large else 0)
    if _all_reach(values, cap):
        if up is not None:
            flags: tuple[Flag, ...] = ("large_step",) if up.large else ()
            return s.repeated("progress_load", e, up.load, e.r_min, *flags)
        rung = s.rung(e)
        if s.h.rule != "ladder" or rung + 1 == len(s.h.ladder):
            return s.repeated("hold", e, last.load, e.r_max, "exhausted")
        if _sessions_at_top(s, last) < q.sessions_to_advance:
            return s.repeated("hold", e, last.load, e.r_max)
        harder = s.h.ladder[rung + 1]
        return s.repeated("advance", harder, _carried(harder, last.load), harder.r_min)
    if last.kind == "regular" and _stalled(s):
        return _deload(s, last)
    targets = [
        None if v is None else min(cap, max(e.r_min, v + e.step))
        for v in last.rounds(s.sets_for(e))
    ]
    lowest = min((t for t in targets if t is not None), default=float(e.r_min))
    return Prescription(
        "progress_reps", e, last.load, tuple(lowest if t is None else t for t in targets)
    )


def _sessions_at_top(s: _Ladder, last: Exposure) -> int:
    """Regular sessions in a row, ending now, at this variation and load with every set there."""
    streak = 0
    for x in reversed(s.regular):
        same = x.exercise.key == last.exercise.key and abs(x.kg - last.kg) <= EPSILON
        if not (same and _all_reach(s.judged(x), x.exercise.r_max)):
            break
        streak += 1
    return streak


def _carried(harder: Exercise, load: Load) -> Load:
    """Half the load the harder variation can also take, at an available weight (R8.8)."""
    if harder.big_jump:
        return {}
    kept: Load = {s.key: load[s.key] for s in harder.slots if s.key in load}
    if not kept:
        return {}
    half = loads.lighter_load(harder.slots, harder.bodyweight, kept, CARRIED_LOAD)
    return half if half != kept else {}


def _stalled(s: _Ladder) -> bool:
    """None of the last sessions beat the first of them; a deload starts the count again (R8.11)."""
    n = s.h.params.stall_exposures
    fresh: list[Exposure] = []
    for x in reversed(s.h.exposures):
        if x.kind == "deload":
            break
        if x.kind == "regular":
            fresh.insert(0, x)
    window = [s.measure(x) for x in fresh[-n:]]
    return len(window) == n and all(m <= window[0] for m in window[1:])


def drop_set_prescription(segments: Sequence[History], day: date) -> list[Prescription]:
    """Each segment by its own repetitions; what they share changes only together (R8.13)."""
    out = [next_prescription(h, day) for h in segments]
    if len({p.outcome for p in out}) == 1:
        return out
    return [_waiting(h) if p.outcome in SHARED else p for p, h in zip(out, segments, strict=True)]


def _waiting(h: History) -> Prescription:
    s = _Ladder(h)
    last = s.base[-1]
    floor = float(last.exercise.r_min)
    held = s.repeated("hold", last.exercise, last.load, 0, "waits_for_segments")
    values = tuple(
        floor if v is None else max(floor, v) for v in last.rounds(s.sets_for(last.exercise))
    )
    return replace(held, targets=values)
