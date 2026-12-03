"""Weight trend, energy expenditure and targets (architecture §5; requirements R3.8-R3.12, R5.23;
I10).

The specification is test_vectors/reference.py; this module passes the `weight_trend`,
`expenditure` and `targets` suites. It is pure: inputs and outputs are plain values, so the
import (slice 6) can bound imported sets with `protein_bound` and `propose_targets` can use the
rest after increment 1.
"""

import math
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from health_planner.domain.errors import DomainError
from health_planner.domain.units import round_half_up

TREND_SMOOTHING = 0.10
WINDOW_DAYS = 28
ENERGY_DENSITY_KCAL_PER_KG = 7700
RATE_PCT_MIN, RATE_PCT_MAX = 0.5, 1.0
PROTEIN_G_PER_KG_MIN, PROTEIN_G_PER_KG_MAX = 1.6, 2.2
KCAL_FLOOR = 1500
FAT_FLOOR_SHARE = 0.20
KCAL_PER_G_FAT = 9
CADENCE_DAYS = 14
MAX_CHANGE_KCAL = 150
PROTEIN_MAX_G_PER_KG = 2.5  # Bilsborough & Mann, 2006
PROTEIN_MAX_ENERGY_SHARE = 0.35  # IOM acceptable range, 10-35% of energy
KCAL_PER_G_PROTEIN = 4
KCAL_STEP = 50
AVERAGE_WINDOW_DAYS = (3, 28)  # R2.20
RATE_MIN_WEIGH_INS = 3


def weight_trend(weights: list[float | None]) -> list[float | None]:
    """Exponential smoothing over consecutive days; a day without a weight carries the trend."""
    trend: float | None = None
    out: list[float | None] = []
    for w in weights:
        if w is not None:
            trend = w if trend is None else trend + TREND_SMOOTHING * (w - trend)
        out.append(trend)
    return out


@dataclass(frozen=True)
class Mean:
    mean: float | None
    n: int


@dataclass(frozen=True)
class WindowChange:
    current: Mean
    previous: Mean
    difference: float | None
    per_week: float | None


def _check_window(window: int) -> None:
    low, high = AVERAGE_WINDOW_DAYS
    if not low <= window <= high:
        raise DomainError("invalid_argument", f"window_days is {low}-{high}")


def moving_average(values: list[float | None], window: int) -> list[Mean]:
    """Per consecutive day, the mean of the values in the window ending that day, over the days
    that have one, with how many entered (R2.20). A day without a value does not break it."""
    _check_window(window)
    out = []
    for i in range(len(values)):
        seen = [x for x in values[max(0, i - window + 1) : i + 1] if x is not None]
        out.append(Mean(sum(seen) / len(seen) if seen else None, len(seen)))
    return out


def window_change(values: list[float | None], window: int) -> WindowChange:
    """The last window's mean against the one before it, and that difference per 7 days, null
    unless both windows hold RATE_MIN_WEIGH_INS values (R2.20)."""
    _check_window(window)
    if len(values) < 2 * window:
        raise DomainError("invalid_argument", "two windows of days are needed")
    current = moving_average(values[-window:], window)[-1]
    previous = moving_average(values[-2 * window : -window], window)[-1]
    difference = None
    if current.mean is not None and previous.mean is not None:
        difference = current.mean - previous.mean
    rate = None
    if difference is not None and min(current.n, previous.n) >= RATE_MIN_WEIGH_INS:
        rate = difference / window * 7
    return WindowChange(current, previous, difference, rate)


def ols_slope(ys: list[float]) -> float:
    n = len(ys)
    x_mean, y_mean = (n - 1) / 2, sum(ys) / n
    num = sum((x - x_mean) * (y - y_mean) for x, y in enumerate(ys))
    den = sum((x - x_mean) ** 2 for x in range(n))
    return num / den


def mifflin_st_jeor(sex: str, weight_kg: float, height_cm: float, age_years: int) -> float:
    base = 10 * weight_kg + 6.25 * height_cm - 5 * age_years
    return base + (5 if sex == "male" else -161)


def age_on(birth: date, on: date) -> int:
    return on.year - birth.year - ((on.month, on.day) < (birth.month, birth.day))


def expenditure(days: list[dict[str, Any]], as_of: date, profile: dict[str, Any]) -> dict[str, Any]:
    """Expenditure from the 28 complete diet days before as_of, or the formula prior (R3.8)."""
    by_day = {d["day"]: d for d in days}
    first = min(by_day)
    span = (as_of - first).days
    series = [by_day.get(first + timedelta(i), {}) for i in range(span)]
    trend = weight_trend([d.get("weight_kg") for d in series])
    window = list(range(max(0, span - WINDOW_DAYS), span))
    window_from, window_to = first + timedelta(window[0]), first + timedelta(window[-1])
    latest = next((x for x in reversed(trend) if x is not None), None)
    flagged = [(first + timedelta(i)).isoformat() for i in window if series[i].get("flags")]
    intakes = [series[i]["intake_kcal"] for i in window if series[i].get("intake_kcal") is not None]
    window_trend = [trend[i] for i in window]
    if len(window) == WINDOW_DAYS and None not in window_trend and intakes:
        slope = ols_slope([x for x in window_trend if x is not None])
        mean_intake = sum(intakes) / len(intakes)
        return {
            "method": "adaptive",
            "kcal": mean_intake - slope * ENERGY_DENSITY_KCAL_PER_KG,
            "window_from": window_from.isoformat(),
            "window_to": window_to.isoformat(),
            "mean_intake_kcal": mean_intake,
            "intake_days": len(intakes),
            "trend_slope_kg_per_day": slope,
            "trend_weight_kg": latest,
            "energy_density_kcal_per_kg": ENERGY_DENSITY_KCAL_PER_KG,
            "flagged_days": flagged,
        }
    if latest is None:
        raise DomainError("invalid_argument", "the prior needs at least one weigh-in")
    age = age_on(profile["birth_date"], as_of)
    rmr = mifflin_st_jeor(profile["sex"], latest, profile["height_cm"], age)
    return {
        "method": "prior",
        "kcal": rmr * profile["activity_factor"],
        "rmr_kcal": rmr,
        "age_years": age,
        "trend_weight_kg": latest,
        "activity_factor": profile["activity_factor"],
        "flagged_days": flagged,
    }


def weekly_average(kcal: dict[str, float], pattern: dict[str, int]) -> float:
    return sum(pattern[t] * kcal[t] for t in pattern) / 7


def _check_pattern(pattern: dict[str, int], offsets: dict[str, float]) -> None:
    if sum(pattern.values()) != 7 or set(pattern) - set(offsets):
        raise DomainError("invalid_argument", "weekly_pattern must cover 7 days of known day types")


def protein_bound(kcal: float, trend_weight_kg: float) -> int:
    """The sane upper bound of a day type's protein (R5.23): 2.5 g/kg and 35% of energy."""
    return math.floor(
        min(
            PROTEIN_MAX_G_PER_KG * trend_weight_kg,
            PROTEIN_MAX_ENERGY_SHARE * kcal / KCAL_PER_G_PROTEIN,
        )
    )


def _spread(
    base: float,
    protein: float,
    trend_weight_kg: float,
    settings: dict[str, Any],
    adjustments: list[str],
) -> dict[str, dict[str, float]]:
    if settings["protein_g_max"] < protein:
        raise DomainError("out_of_range", "the protein ceiling is below the protein target")
    targets = {}
    for t, offset in settings["offsets"].items():
        kcal = round_half_up(base + offset, KCAL_STEP)
        if kcal < KCAL_FLOOR:
            kcal = KCAL_FLOOR
            if "floor_applied" not in adjustments:
                adjustments.append("floor_applied")
        protein_max = min(settings["protein_g_max"], protein_bound(kcal, trend_weight_kg))
        if protein_max < settings["protein_g_max"] and "protein_max_bounded" not in adjustments:
            adjustments.append("protein_max_bounded")
        protein_t = min(protein, protein_max)
        if protein_t < protein and "protein_bounded" not in adjustments:
            adjustments.append("protein_bounded")
        targets[t] = {
            "kcal": kcal,
            "protein_g": protein_t,
            "protein_g_max": protein_max,
            "fat_g_min": round_half_up(FAT_FLOOR_SHARE * kcal / KCAL_PER_G_FAT),
        }
    return targets


def propose_targets(
    expenditure_kcal: float,
    trend_weight_kg: float,
    settings: dict[str, Any],
    as_of: date,
    previous: dict[str, Any] | None,
) -> dict[str, Any]:
    """A target set per day type, or not_due under the cadence rule (architecture §5)."""
    pattern, offsets = settings["weekly_pattern"], settings["offsets"]
    _check_pattern(pattern, offsets)
    if previous is not None:
        due = date.fromisoformat(previous["effective_from"]) + timedelta(CADENCE_DAYS)
        if as_of < due:
            return {"status": "not_due", "next_due": due.isoformat()}
    adjustments: list[str] = []
    rate = min(max(settings["rate_pct_per_week"], RATE_PCT_MIN), RATE_PCT_MAX)
    if rate != settings["rate_pct_per_week"]:
        adjustments.append("rate_clamped")
    deficit = rate / 100 * trend_weight_kg * ENERGY_DENSITY_KCAL_PER_KG / 7
    weekly = expenditure_kcal - deficit
    if previous is not None:
        prev_weekly = weekly_average(previous["kcal"], previous["weekly_pattern"])
        capped = min(max(weekly, prev_weekly - MAX_CHANGE_KCAL), prev_weekly + MAX_CHANGE_KCAL)
        if capped != weekly:
            adjustments.append("change_capped")
            weekly = capped
    base = weekly - sum(pattern[t] * offsets[t] for t in pattern) / 7
    per_kg = min(max(settings["protein_g_per_kg"], PROTEIN_G_PER_KG_MIN), PROTEIN_G_PER_KG_MAX)
    if per_kg != settings["protein_g_per_kg"]:
        adjustments.append("protein_clamped")
    protein = round_half_up(per_kg * trend_weight_kg)
    targets = _spread(base, protein, trend_weight_kg, settings, adjustments)
    return {
        "status": "proposed",
        "effective_from": as_of.isoformat(),
        "deficit_kcal": deficit,
        "weekly_kcal_unrounded": weekly,
        "weekly_kcal": weekly_average({t: x["kcal"] for t, x in targets.items()}, pattern),
        "rate_pct_per_week": rate,
        "weekly_pattern": pattern,
        "targets": targets,
        "adjustments": adjustments,
    }


def respread_targets(
    previous: dict[str, Any], settings: dict[str, Any], as_of: date
) -> dict[str, Any]:
    """A new weekly pattern re-spreads the weekly average of the set in force (R3.11)."""
    pattern, offsets = settings["weekly_pattern"], settings["offsets"]
    _check_pattern(pattern, offsets)
    if pattern == previous["weekly_pattern"]:
        raise DomainError("invalid_argument", "the weekly pattern did not change")
    weekly = weekly_average(previous["kcal"], previous["weekly_pattern"])
    base = weekly - sum(pattern[t] * offsets[t] for t in pattern) / 7
    adjustments = ["respread"]
    targets = _spread(
        base, previous["protein_g"], previous["trend_weight_kg"], settings, adjustments
    )
    return {
        "status": "proposed",
        "effective_from": as_of.isoformat(),
        "weekly_kcal_unrounded": weekly,
        "weekly_kcal": weekly_average({t: x["kcal"] for t, x in targets.items()}, pattern),
        "weekly_pattern": pattern,
        "targets": targets,
        "adjustments": adjustments,
    }


def manual_protein(
    current: dict[str, dict[str, float | None]], per_kg: float, trend_weight_kg: float
) -> dict[str, Any]:
    """The set in force with protein moved to per_kg of trend weight, for a reason the operator
    states (a temporary block, 2026-12-02). It may leave the 1.6-2.2 g/kg range of propose_targets,
    but never R5.23: each type stays under its ceiling and 2.5 g/kg and 35% of its energy. Energy
    and the fat floor are kept as they are."""
    if not PROTEIN_G_PER_KG_MIN <= per_kg <= PROTEIN_MAX_G_PER_KG:
        raise DomainError(
            "out_of_range",
            f"protein must be {PROTEIN_G_PER_KG_MIN}-{PROTEIN_MAX_G_PER_KG} g/kg, not {per_kg}",
        )
    protein = round_half_up(per_kg * trend_weight_kg)
    adjustments: list[str] = []
    targets: dict[str, dict[str, float | None]] = {}
    for day_type, values in sorted(current.items()):
        kcal = values["kcal"]
        if kcal is None:
            raise DomainError("invalid_argument", f"{day_type} has no energy target to bound with")
        bound = protein_bound(kcal, trend_weight_kg)
        ceiling = values["protein_g_max"]
        protein_max = bound if ceiling is None else min(ceiling, bound)
        if (
            ceiling is not None
            and protein_max < ceiling
            and "protein_max_bounded" not in adjustments
        ):
            adjustments.append("protein_max_bounded")
        protein_t = min(protein, protein_max)
        if protein_t < protein and "protein_bounded" not in adjustments:
            adjustments.append("protein_bounded")
        targets[day_type] = values | {"protein_g": protein_t, "protein_g_max": protein_max}
    return {"protein_g": protein, "targets": targets, "adjustments": adjustments}
