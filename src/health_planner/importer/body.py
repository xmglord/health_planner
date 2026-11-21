"""Composición Corporal → body_measurement (requirements §4.1, §4.5; D4, D15, D18; R4.11).

A measurement carries its diet day and no time (R4.11). Its condition is normalized through the
overrides table; a wording the table lacks is a decision. Fasting remarks are not imported (rule
4): the table maps those wordings to the plain condition. A second measurement kept in a note
(D18) comes in through the overrides, with the one that counts.
"""

import re
from dataclasses import dataclass
from datetime import date
from typing import Any

from health_planner.importer.overrides import Overrides
from health_planner.importer.report import Line
from health_planner.importer.workbook import Row, as_date

# Another weight kept in a note (D18): "87.8 kg", or a reading as "(88.1 / 26.5 / 36.2 / 10)".
WEIGHT_IN_NOTE = re.compile(
    r"\b(\d{2,3}[.,]\d)\s*kg\b|\((\d{2,3}[.,]\d)\s*/\s*(\d{1,2}[.,]\d)\s*/"
    r"\s*(\d{1,2}[.,]\d)\s*/\s*(\d{1,2}(?:[.,]\d)?)\)"
)
WEIGHT_KG = (30.0, 300.0)
FAT_PCT = (2.0, 70.0)


@dataclass
class Measurement:
    day: date
    weight_kg: float
    fat_pct: float | None
    muscle_pct: float | None
    visceral_fat: float | None
    condition: str | None
    counts_for_day: bool


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, int | float) else None


def transform(rows: list[Row], overrides: Overrides) -> tuple[list[Measurement], list[Line]]:
    out: list[Measurement] = []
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
        weight = _num(v["Peso (kg)"])
        if weight is None:
            line.action = "dropped"
            line.defect("D4")  # a day without a measurement has no row
            continue
        wording = v["Condición"]
        if wording is not None and wording not in overrides.conditions:
            line.decide(f'condition {wording!r}: map it in [conditions] ("" for none)')
        condition = overrides.conditions.get(wording) if wording is not None else None
        if wording is not None and condition != wording:
            line.defect("D15")
            line.change("condition", wording, condition)
        fat, muscle = _num(v["% Grasa"]), _num(v["% Músculo"])
        if not WEIGHT_KG[0] <= weight <= WEIGHT_KG[1]:
            line.decide(f"weight {weight:g} kg is outside {WEIGHT_KG}")
        if fat is not None and not FAT_PCT[0] <= fat <= FAT_PCT[1]:
            line.decide(f"body fat {fat:g}% is outside {FAT_PCT}")
        day_rows = [
            Measurement(day, weight, fat, muscle, _num(v["Grasa visceral"]), condition, True)
        ]
        key = day.isoformat()
        note = str(v["Notas"] or "")
        found = WEIGHT_IN_NOTE.search(note)
        if found and key not in overrides.extra_measurements:
            line.defect("D18")
            line.decide(
                f"the note names another weight ({found[0]}): add it under [extra_measurements] "
                "(an empty list if it is not a measurement) and pick it in [counting]"
            )
        for extra in overrides.extra_measurements.get(key, []):
            line.defect("D18")
            day_rows.append(
                Measurement(
                    day,
                    float(extra["weight_kg"]),
                    extra.get("fat_pct"),
                    extra.get("muscle_pct"),
                    extra.get("visceral_fat"),
                    extra.get("condition"),
                    False,
                )
            )
        if len(day_rows) > 1:
            chosen = overrides.counting.get(key)
            if chosen is None or not 0 <= chosen < len(day_rows):
                line.decide(f"{len(day_rows)} measurements: give [counting] {key} = index "
                            "(0 is the sheet's row)")  # fmt: skip
                chosen = 0
            for i, m in enumerate(day_rows):
                m.counts_for_day = i == chosen
            line.change("measurements", 1, len(day_rows))
        out.extend(day_rows)
    return out, lines
