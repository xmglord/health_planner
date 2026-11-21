"""The pantry recount (R4.7): the opening balance of every imported product.

The dry run writes a CSV the user fills in at the pantry, one row per imported product, with its
unit and conversions and the sheet's Inventario detail beside it only as a reminder (D10). A
later dry run keeps the counts already filled in and refreshes the rest, so the list can be
written days ahead and re-run at the cutover. A blank count is zero, except for a product the
sheet shows with stock, whose blank blocks `--apply`: nothing is forgotten silently.
"""

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from health_planner.domain.errors import DomainError
from health_planner.domain.stock import as_stock
from health_planner.domain.units import ProductConversions, Quantity
from health_planner.importer.products import ProductRecord
from health_planner.importer.workbook import Row

COLUMNS = (
    "product", "imported_as", "unit", "piece_weight_g", "package_quantity", "sheet", "count",
    "count_unit",
)  # fmt: skip
COUNT_UNITS = ("g", "ml", "piece", "package")


@dataclass
class Entry:
    product: str  # the sheet's name, the key of the row
    imported_as: str
    unit: str
    piece_weight_g: float | None
    package_quantity: float | None
    sheet: str  # the Inventario detail, a reminder only (D10)
    sheet_has_stock: bool
    count: str
    count_unit: str
    stock: float | None = None  # the opening balance, in the product's unit, as sold
    status: str = "zero"  # counted, zero, missing, invalid, not_imported

    @property
    def blocks(self) -> bool:
        return self.status in ("missing", "invalid", "not_imported")


@dataclass
class Recount:
    entries: list[Entry]
    unmatched_sheet_rows: list[str]  # Inventario rows naming no product: shown, not imported

    @property
    def ready(self) -> bool:
        return not any(e.blocks for e in self.entries)


def _fmt(value: float | None) -> str:
    return "" if value is None else f"{value:g}"


def _sheet_text(rows: list[Row]) -> tuple[str, bool]:
    parts, has_stock = [], False
    for row in rows:
        v = row.values
        amount = v["Cantidad"]
        if isinstance(amount, int | float) and amount > 0:
            has_stock = True
        text = " ".join(str(x) for x in (_fmt_any(amount), v["Unidad"]) if x is not None)
        if v["Detalle"] is not None:
            text = f"{text} ({v['Detalle']})" if text else str(v["Detalle"])
        parts.append(text)
    return "; ".join(parts), has_stock


def _fmt_any(value: Any) -> str | None:
    if value is None:
        return None
    return f"{value:g}" if isinstance(value, int | float) else str(value)


def _conversions(cols: dict[str, Any]) -> ProductConversions:
    return ProductConversions(
        unit=cols["unit"],
        basis_quantity=cols["basis_quantity"],
        basis_unit=cols["basis_unit"],
        basis_state=cols["basis_state"],
        piece_weight_g=cols["piece_weight_g"],
        density_g_per_ml=cols["density_g_per_ml"],
        yield_ratio=cols["yield_ratio"],
        package_quantity=cols["package_quantity"],
    )


def _number(text: str) -> float | None:
    try:
        value = float(text.strip().replace(",", "."))
    except ValueError:
        return None
    return value if value >= 0 else None


def read_counts(path: Path) -> dict[str, dict[str, str]]:
    """The rows of a recount file already written, keyed by the sheet's product name."""
    with path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        if tuple(reader.fieldnames or ()) != COLUMNS:
            raise ValueError(f"{path} has columns {reader.fieldnames}, expected {list(COLUMNS)}")
        rows: dict[str, dict[str, str]] = {}
        for row in reader:
            name = (row["product"] or "").strip()
            if not name:
                continue
            if name in rows:
                raise ValueError(f"{path} lists {name!r} twice")
            rows[name] = {k: (v or "").strip() for k, v in row.items()}
        return rows


def build(
    records: list[ProductRecord],
    inventory: list[Row],
    counts: dict[str, dict[str, str]],
) -> Recount:
    by_name: dict[str, list[Row]] = {}
    for row in inventory:
        name = row.values["Producto"]
        if name is not None:
            by_name.setdefault(str(name), []).append(row)
    imported = {r.sheet_name for r in records}
    unmatched = sorted(n for n in by_name if n not in imported)

    entries = []
    for record in records:
        cols = record.columns
        sheet, has_stock = _sheet_text(by_name.get(record.sheet_name, []))
        given = counts.get(record.sheet_name, {})
        entry = Entry(
            product=record.sheet_name,
            imported_as=cols["name"],
            unit=cols["unit"] or "",
            piece_weight_g=cols["piece_weight_g"],
            package_quantity=cols["package_quantity"],
            sheet=sheet,
            sheet_has_stock=has_stock,
            count=given.get("count", ""),
            count_unit=given.get("count_unit", "") or (cols["unit"] or ""),
        )
        _settle(entry, cols)
        entries.append(entry)
    for name in sorted(set(counts) - imported):  # kept in the file, so nothing is lost
        given = counts[name]
        entries.append(
            Entry(
                name,
                "",
                "",
                None,
                None,
                "",
                False,
                given.get("count", ""),
                given.get("count_unit", ""),
                None,
                "not_imported",
            )
        )
    return Recount(entries, unmatched)


def _settle(entry: Entry, cols: dict[str, Any]) -> None:
    if not entry.count:
        entry.status = "missing" if entry.sheet_has_stock else "zero"
        entry.stock = None if entry.sheet_has_stock else 0.0
        return
    value = _number(entry.count)
    if value is None or entry.count_unit not in COUNT_UNITS:
        entry.status = "invalid"
        return
    if value == 0:  # counted and found none: settles a sheet that showed stock
        entry.stock, entry.status = 0.0, "counted"
        return
    try:
        stock = as_stock(_conversions(cols), Quantity(value, entry.count_unit, "as_sold"))
    except (DomainError, TypeError, KeyError):
        entry.status = "invalid"  # no conversion to the product's unit, or the product is unsettled
        return
    entry.stock, entry.status = stock, "counted"


def write(path: Path, recount: Recount) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(COLUMNS)
        for e in recount.entries:
            writer.writerow(
                (
                    e.product,
                    e.imported_as,
                    e.unit,
                    _fmt(e.piece_weight_g),
                    _fmt(e.package_quantity),
                    e.sheet,
                    e.count,
                    e.count_unit,
                )
            )


STATUS_TEXT = {
    "counted": "counted",
    "zero": "blank: zero",
    "missing": "**blank, but the sheet shows stock: count it (0 if there is none)**",
    "invalid": "**not a count: a number ≥ 0 in g, ml, piece or package the product converts**",
    "not_imported": "**not an imported product: delete the row**",
}


def render(recount: Recount) -> list[str]:
    lines = [
        "",
        "## Recount (Despensa, Inventario; R4.7)",
        "",
        "The sheet column is a reminder, never a value (D10). Opening balances are in the "
        "product's unit, as sold.",
        "",
        "| Product | Unit | Sheet | Count | Opening balance | Status |",
        "|---|---|---|---|---|---|",
    ]
    for e in recount.entries:
        count = f"{e.count} {e.count_unit}" if e.count else ""
        lines.append(
            f"| {_cell(e.product)} | {e.unit} | {_cell(e.sheet)} | {_cell(count)} "
            f"| {_fmt(e.stock)} | {STATUS_TEXT[e.status]} |"
        )
    if recount.unmatched_sheet_rows:
        lines += ["", "Inventario rows that name no imported product (not imported, D10): "
                  + ", ".join(_cell(n) for n in recount.unmatched_sheet_rows)]  # fmt: skip
    return lines


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")
