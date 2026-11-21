"""The import command (R4.1, R4.2): a dry run that writes the review report, and nothing else."""

from dataclasses import dataclass
from pathlib import Path

from health_planner.importer import body, products
from health_planner.importer import days as day_rules
from health_planner.importer import overrides as overrides_file
from health_planner.importer.report import Line, render
from health_planner.importer.workbook import (
    BODY_COLUMNS,
    DIET_COLUMNS,
    PRODUCT_COLUMNS,
    read_tab,
)


@dataclass
class Plan:
    products: list[products.ProductRecord]
    days: list[day_rules.DayRecord]
    target_sets: list[day_rules.TargetSet]
    measurements: list[body.Measurement]
    sections: dict[str, list[Line]]

    @property
    def clean(self) -> bool:
        return not any(
            line.action == "needs_decision" for group in self.sections.values() for line in group
        )


def plan(despensa: Path, registro: Path, overrides_path: Path | None) -> Plan:
    ov = overrides_file.load(overrides_path)
    product_rows = read_tab(despensa, "Productos", PRODUCT_COLUMNS)
    diet_rows = read_tab(registro, "Dieta", DIET_COLUMNS)
    body_rows = read_tab(registro, "Composición Corporal", BODY_COLUMNS)
    product_records, product_lines = products.transform(product_rows, ov)
    measurements, body_lines = body.transform(body_rows, ov)
    day_records, target_sets, day_lines, set_lines = day_rules.transform(
        diet_rows, measurements, ov
    )
    return Plan(
        product_records,
        day_records,
        target_sets,
        measurements,
        {
            "Products (Despensa, Productos)": product_lines,
            "Target sets (Registro, Dieta)": set_lines,
            "Days (Registro, Dieta)": day_lines,
            "Body measurements (Registro, Composición Corporal)": body_lines,
        },
    )


def dry_run(despensa: Path, registro: Path, overrides_path: Path | None, report: Path) -> Plan:
    p = plan(despensa, registro, overrides_path)
    confirmed = sum(1 for r in p.products if r.confirmed)
    extra = [
        "## What would be written",
        "",
        f"- {len(p.products)} products, {confirmed} confirmed and "
        f"{len(p.products) - confirmed} proposed (I6)",
        f"- {len(p.days)} days with a legacy summary each (D9)",
        f"- {len(p.target_sets)} target sets",
        f"- {len(p.measurements)} body measurements",
        f"- Clean: {'yes' if p.clean else 'no, settle every needs_decision first'}",
    ]
    report.write_text(render(p.sections, extra), encoding="utf-8")
    return p
