"""The next run of each kind (ADR 0007, rules R1-R8; requirements R8.26-R8.30).

Three kinds: easy runs progress by time, the long run by distance, and intervals by repeats. A run
that went as planned moves the next one; anything else repeats it, and after some days without that
kind of run it is repeated before it grows. Nothing here knows of Garmin or the database.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

Kind = Literal["easy", "long", "intervals"]
Outcome = Literal["start", "progress", "hold", "hold_gap", "hold_max", "capped"]

LONGEST_DAYS = 30  # R1
LONGEST_GROWTH = 1.10
WEEK_GROWTH = 1.30  # R7
UNDER_SHARE = 0.90  # of the main part under the cap: "stayed easy" (convention)
GAP_DAYS = 10  # without that kind of run, the last one is repeated first (convention)
STALE_DAYS = 28  # after this, it starts again (convention)
SHORTEST_M = 100.0


@dataclass(frozen=True)
class Limits:
    """In bpm, from the user's own settings (R2)."""

    easy_cap: int  # the top of zone 2
    easy_back: int  # over the cap, slow down or walk until here (R8)
    work_low: int  # R6: 90-95% of the maximum
    work_high: int
    recovery_high: int  # about 70%


@dataclass(frozen=True)
class Rules:
    easy_start_s: int = 30 * 60
    easy_step_s: int = 5 * 60
    easy_max_s: int = 60 * 60
    long_start_m: float = 5000.0
    long_target_m: float = 10000.0
    repeats_start: int = 4
    repeats_max: int = 6
    work_s: int = 4 * 60
    recovery_s: int = 3 * 60


@dataclass(frozen=True)
class Run:
    """One done. `kind` is None when it was none of the three: it still counts as distance."""

    day: date
    kind: Kind | None
    distance_m: float
    main_s: float = 0.0
    under_share: float | None = None  # of the main part, under the easy cap
    repeats: int = 0
    as_planned: bool | None = None  # intervals: every repeat in range and every recovery back
    one_off: bool = False  # a return after an illness: it neither moves nor holds a progression


@dataclass(frozen=True)
class Next:
    kind: Kind
    outcome: Outcome
    main_s: int | None = None
    distance_m: float | None = None
    repeats: int | None = None
    last: Run | None = None


def limits(maximum: int, zone_2_top: int, highest_seen: int | None = None) -> Limits:
    """Intervals are measured against the maximum the user has reached when the watch's setting is
    well above it: 90% of a maximum nobody has seen is a target nobody can hold."""
    top = maximum
    if highest_seen is not None and highest_seen < 0.95 * maximum:
        top = highest_seen
    return Limits(
        zone_2_top,
        zone_2_top - 8,
        round(0.90 * top),
        round(0.95 * top),
        round(0.70 * maximum),
    )


def longest(history: Sequence[Run], day: date) -> float | None:
    since = day - timedelta(LONGEST_DAYS)
    return max((r.distance_m for r in history if since <= r.day < day), default=None)


def _last(history: Sequence[Run], kind: Kind, day: date) -> Run | None:
    done = [r for r in history if r.kind == kind and not r.one_off and r.day < day]
    return max(done, key=lambda r: r.day, default=None)


def _easy_went_well(history: Sequence[Run], last: Run) -> bool:
    """R4: every easy run of the week that ends with the last one stayed under the cap."""
    week = [
        r
        for r in history
        if r.kind == "easy" and not r.one_off and last.day - timedelta(7) < r.day <= last.day
    ]
    return all(r.under_share is not None and r.under_share >= UNDER_SHARE for r in week)


def next_run(kind: Kind, history: Sequence[Run], day: date, rules: Rules) -> Next:
    last = _last(history, kind, day)
    fresh = last is not None and (day - last.day).days <= STALE_DAYS
    gap = last is not None and (day - last.day).days > GAP_DAYS
    match kind:
        case "easy":
            if last is None or not fresh:
                return Next(kind, "start", main_s=rules.easy_start_s, last=last)
            before = max(rules.easy_step_s * round(last.main_s / rules.easy_step_s), 0)
            before = min(max(before, rules.easy_start_s), rules.easy_max_s)
            if gap:
                return Next(kind, "hold_gap", main_s=before, last=last)
            if before >= rules.easy_max_s:
                return Next(kind, "hold_max", main_s=rules.easy_max_s, last=last)
            if _easy_went_well(history, last):
                return Next(kind, "progress", main_s=before + rules.easy_step_s, last=last)
            return Next(kind, "hold", main_s=before, last=last)
        case "long":
            return _long(history, day, rules, last, fresh, gap)
        case "intervals":
            if last is None or not fresh or not last.repeats:
                return Next(kind, "start", repeats=rules.repeats_start, last=last)
            repeats = min(max(last.repeats, rules.repeats_start), rules.repeats_max)
            if gap:
                return Next(kind, "hold_gap", repeats=repeats, last=last)
            if repeats >= rules.repeats_max:
                return Next(kind, "hold_max", repeats=repeats, last=last)
            if last.as_planned:
                return Next(kind, "progress", repeats=repeats + 1, last=last)
            return Next(kind, "hold", repeats=repeats, last=last)


def _long(
    history: Sequence[Run], day: date, rules: Rules, last: Run | None, fresh: bool, gap: bool
) -> Next:
    """R5 under R1: ten percent over the longest of thirty days, whatever kind that one was."""
    outcome: Outcome
    if last is None or not fresh:
        outcome, wanted = "start", rules.long_start_m
    elif gap:
        outcome, wanted = "hold_gap", min(last.distance_m, rules.long_target_m)
    elif last.distance_m >= rules.long_target_m:
        outcome, wanted = "hold_max", rules.long_target_m
    else:
        outcome, wanted = "progress", min(LONGEST_GROWTH * last.distance_m, rules.long_target_m)
    top = longest(history, day)
    if top is not None and wanted > LONGEST_GROWTH * top:
        outcome, wanted = "capped", LONGEST_GROWTH * top
    # Down to a hectometre, so that rounding never goes over the cap.
    return Next("long", outcome, distance_m=SHORTEST_M * int(wanted / SHORTEST_M + 1e-6), last=last)


def week_limit(history: Sequence[Run], monday: date) -> float | None:
    """R7, in metres. After a light week the mean of the last four is the base: 30% over a week in
    bed would keep a runner in bed. None without any run in those weeks."""
    weeks = [
        sum(r.distance_m for r in history if start <= r.day < start + timedelta(7))
        for start in (monday - timedelta(7 * n) for n in range(1, 5))
    ]
    base = max(weeks[0], sum(weeks) / len(weeks))
    return WEEK_GROWTH * base if base else None
