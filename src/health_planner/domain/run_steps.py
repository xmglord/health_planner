"""A run as steps for the watch, and what an activity did of them (requirements R8.33).

The watch cuts a lap at every step, so a step is read by adding up the laps in a row that share
its number. The limits are the prescription's: the watch's own zones do not answer whether the
run stayed under them.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import groupby
from typing import Literal

from health_planner.domain.runs import Limits, Next, Rules

Role = Literal["warmup", "main", "work", "recovery", "cooldown"]
CHART_POINTS = 48
EASY_FLOOR = 40  # under the cap: a range for the watch, which has no "at most"


@dataclass(frozen=True)
class RunStep:
    role: Role
    seconds: int | None = None
    metres: float | None = None
    low: int | None = None
    high: int | None = None


@dataclass(frozen=True)
class RunRepeat:
    times: int
    steps: tuple[RunStep, ...]


Steps = tuple[RunStep | RunRepeat, ...]


@dataclass(frozen=True)
class Lap:
    step: int | None  # the watch's number for the step; None after the last one
    seconds: float
    metres: float


@dataclass(frozen=True)
class Beat:
    second: float  # from the start of the activity
    bpm: int


@dataclass(frozen=True)
class Judged:
    main_s: float
    under_share: float | None
    repeats: int
    as_planned: bool | None
    chart: list[int]


def build(n: Next, limits: Limits, rules: Rules) -> Steps:
    easy = {"low": limits.easy_cap - EASY_FLOOR, "high": limits.easy_cap}
    if n.kind == "easy":
        return (
            RunStep("warmup", 5 * 60),
            RunStep("main", n.main_s, None, **easy),
            RunStep("cooldown", 3 * 60),
        )
    if n.kind == "long":
        return (RunStep("main", None, n.distance_m, **easy),)
    work = RunStep("work", rules.work_s, None, limits.work_low, limits.work_high)
    back = limits.recovery_high
    recovery = RunStep("recovery", rules.recovery_s, None, back - EASY_FLOOR, back)
    return (
        RunStep("warmup", 10 * 60),
        RunRepeat(n.repeats or rules.repeats_start, (work, recovery)),
        RunStep("cooldown", 5 * 60),
    )


def in_order(steps: Steps) -> list[RunStep]:
    out: list[RunStep] = []
    for s in steps:
        out += list(s.steps) * s.times if isinstance(s, RunRepeat) else [s]
    return out


def seconds(steps: Steps, metres_per_second: float | None) -> float | None:
    """How long it takes, at the pace of the last easy runs where it is a distance."""
    total = 0.0
    for s in in_order(steps):
        if s.seconds is not None:
            total += s.seconds
        elif s.metres is not None and metres_per_second:
            total += s.metres / metres_per_second
        else:
            return None
    return total


def _spans(laps: Sequence[Lap]) -> list[tuple[float, float]]:
    out, at = [], 0.0
    for step, group in groupby(laps, key=lambda x: x.step):
        length = sum(x.seconds for x in group)
        if step is not None:
            out.append((at, at + length))
        at += length
    return out


def _within(beats: Sequence[Beat], span: tuple[float, float]) -> list[int]:
    return [b.bpm for b in beats if span[0] <= b.second < span[1]]


def _under(values: Sequence[int], cap: int) -> float | None:
    return sum(v <= cap for v in values) / len(values) if values else None


def chart(beats: Sequence[Beat]) -> list[int]:
    if not beats:
        return []
    size = max(len(beats) / CHART_POINTS, 1.0)
    out = []
    for i in range(min(CHART_POINTS, len(beats))):
        part = beats[int(i * size) : max(int((i + 1) * size), int(i * size) + 1)]
        out.append(round(sum(b.bpm for b in part) / len(part)))
    return out


def judge(steps: Steps, laps: Sequence[Lap], beats: Sequence[Beat], limits: Limits) -> Judged:
    """Against its own plan. A step the run did not get to is one it did not do."""
    done = list(zip(in_order(steps), _spans(laps), strict=False))
    main = [span for s, span in done if s.role in ("main", "work")]
    main_s = sum(b - a for a, b in main)
    work = [(s, span) for s, span in done if s.role == "work"]
    if not any(s.role == "work" for s in in_order(steps)):
        values = [v for span in main for v in _within(beats, span)]
        return Judged(main_s, _under(values, limits.easy_cap), 0, None, chart(beats))
    reached = [max(_within(beats, span), default=0) >= (s.low or 0) for s, span in work]
    recoveries = [(s, span) for s, span in done if s.role == "recovery"]
    back = [min(_within(beats, span), default=999) <= (s.high or 0) for s, span in recoveries]
    planned = sum(s.role == "work" for s in in_order(steps))
    well = len(work) == planned and all(reached) and all(back)
    return Judged(main_s, None, len(work), well, chart(beats))


def judge_free(duration_s: float, beats: Sequence[Beat], limits: Limits) -> Judged:
    """A run without its workout: the whole of it is the main part, and no repeat can be told."""
    return Judged(
        duration_s, _under([b.bpm for b in beats], limits.easy_cap), 0, None, chart(beats)
    )
