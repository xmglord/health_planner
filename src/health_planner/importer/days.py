"""Dieta → day, legacy_daily_summary and target_set rows (requirements §4.1, §4.5; D4, D5, D7, D9;
R5.23).

The sheet's day type is what the day turned out to be (D7). The daily totals were summed by a
model and cannot be audited, so they become legacy summaries (D9). The targets come from the Meta
columns: a new set wherever a day type's target changes (D5), its protein ceiling bounded per
type by the trend weight on the set's first day (R5.23).
"""

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from health_planner.domain.targets import (
    FAT_FLOOR_SHARE,
    KCAL_PER_G_FAT,
    protein_bound,
    weight_trend,
)
from health_planner.domain.units import round_half_up
from health_planner.importer.body import Measurement
from health_planner.importer.overrides import Overrides
from health_planner.importer.report import Line
from health_planner.importer.workbook import Row, as_date

DAY_TYPE = {
    "Fuerza": "strength",
    "Cardio": "cardio",
    "Descanso": "rest",
    "Fuerza+Cardio": "strength_cardio",
}


@dataclass
class DayRecord:
    day: date
    actual_type: str
    atypical: bool
    kcal: float | None
    protein_g: float | None


@dataclass
class TargetSet:
    effective_from: date
    by_type: dict[str, tuple[float, float]] = field(default_factory=dict)  # sheet kcal, protein
    bounded: dict[str, dict[str, float]] = field(default_factory=dict)


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, int | float) else None


def trend_on(measurements: list[Measurement]) -> dict[date, float]:
    """The weight trend for every day from the first counting weigh-in on."""
    counting = {m.day: m.weight_kg for m in measurements if m.counts_for_day}
    if not counting:
        return {}
    first, last = min(counting), max(counting)
    days = [first.fromordinal(o) for o in range(first.toordinal(), last.toordinal() + 1)]
    trend = weight_trend([counting.get(d) for d in days])
    return {d: t for d, t in zip(days, trend, strict=True) if t is not None}


def transform(
    rows: list[Row], measurements: list[Measurement], overrides: Overrides
) -> tuple[list[DayRecord], list[TargetSet], list[Line], list[Line]]:
    records: list[DayRecord] = []
    sets: list[TargetSet] = []
    used: dict[str, bool] = {}  # day types that used the current set's value on some day
    lines: list[Line] = []
    for row in rows:
        v = row.values
        day = as_date(v["Fecha"])
        line = Line(row.ref, day.isoformat() if day else "(blank row)")
        lines.append(line)
        if day is None:
            line.action = "dropped"
            line.defect("D16")
            continue
        day_type = DAY_TYPE.get(v["Tipo de día"])
        if day_type is None:
            line.decide(f"day type {v['Tipo de día']!r} is not one of {sorted(DAY_TYPE)}")
            continue
        line.change("actual_type", v["Tipo de día"], day_type)
        line.defect("D7")
        kcal, protein = _num(v["Kcal consumidas"]), _num(v["Proteína (g)"])
        line.defect("D9")
        atypical = kcal == 0
        if atypical:
            line.defect("D4")
            line.change("flags", None, "atypical")
        records.append(DayRecord(day, day_type, atypical, kcal, protein))
        meta = (_num(v["Meta kcal"]), _num(v["Meta proteína (g)"]))
        if meta[0] is None or meta[1] is None:
            line.decide("the day has no Meta kcal or Meta proteína")
            continue
        current = sets[-1] if sets else None
        value = (meta[0], meta[1])
        if current is None:
            sets.append(TargetSet(day, {day_type: value}))
            used[day_type] = True
        elif current.by_type.get(day_type) == value:
            used[day_type] = True
        elif not used.get(day_type):
            # No day of this type has used the current set yet, so the new value can belong to
            # it: the targets changed on one date, and each type shows it on its next day.
            current.by_type[day_type] = value
            used[day_type] = True
        else:
            sets.append(TargetSet(day, dict(current.by_type) | {day_type: value}))
            used = {day_type: True}

    trend = trend_on(measurements)
    set_lines = []
    for s in sets:
        line = Line(f"Dieta (Meta columns) from {s.effective_from}", "target set")
        line.defect("D5")
        weight = trend.get(s.effective_from) or (min(trend.items())[1] if trend else None)
        if overrides.protein_ceiling_g is None:
            line.decide("protein_ceiling_g: the ceiling agreed in the chat (R2.6)")
        if weight is None:
            line.decide("no weigh-in to bound the protein ceiling with (R5.23)")
        for day_type, (kcal, protein) in sorted(s.by_type.items()):
            ceiling = overrides.protein_ceiling_g
            bound = protein_bound(kcal, weight) if weight is not None else None
            limits = [x for x in (ceiling, bound) if x is not None]
            protein_max = min(limits) if limits else None
            target_protein = min(protein, protein_max) if protein_max is not None else protein
            s.bounded[day_type] = {
                "kcal": kcal,
                "protein_g": target_protein,
                "protein_g_max": protein_max,  # type: ignore[dict-item]
                "fat_g_min": round_half_up(FAT_FLOOR_SHARE * kcal / KCAL_PER_G_FAT),
            }
            line.change(
                day_type,
                f"{kcal:g} kcal, {protein:g} g",
                f"{kcal:g} kcal, {target_protein:g} g, max {protein_max}, "
                f"fat min {s.bounded[day_type]['fat_g_min']:g} g",
            )
        set_lines.append(line)
    return records, sets, lines, set_lines
