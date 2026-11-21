"""Productos → product rows (requirements §4.4, §4.5; D11-D16, D19; R4.9, R4.10, R4.12).

Free text is parsed by the fixed patterns below. What no pattern settles is a decision for the
user in the overrides file, shown in the report with the value a pattern suggested, never taken
as a guess (R4.3).
"""

import re
from dataclasses import dataclass
from typing import Any

from health_planner.importer.overrides import Overrides
from health_planner.importer.report import Line
from health_planner.importer.workbook import Row

CATEGORY = {"Base": "staple", "Ocasional": "occasional", "Único": "one_off", "Opción": "candidate"}
UNIT = {"g": "g", "ml": "ml", "pza": "piece"}
SOURCE = {"Etiqueta": "label", "Estimado": "estimated", "Genérico": "generic"}
NO_BRAND = {"None", "Sin marca", "Genérico"}
BASIS = re.compile(r"^(\d+(?:\.\d+)?)\s*(g|ml|pza)$")
SOURCE_TEXT = re.compile(r"^(\w+)(?:\s*\((.+)\))?$")
PACKAGE = re.compile(r"^~?(\d+(?:\.\d+)?)\s*(g|kg|ml|L)\b")
PIECE_EACH = re.compile(r"~?(\d+(?:\.\d+)?)\s*g c/u")
PIECE_APPROX = re.compile(r"^~(\d+(?:\.\d+)?)\s*g$")
PIECE_TEXT = re.compile(r"1 pza ~(\d+(?:\.\d+)?)\s*g")
PERCENT = re.compile(r"^~?(\d+(?:\.\d+)?)\s*%$")
THAWED = re.compile(r"por 100 g descongelad", re.IGNORECASE)
PREPARED = re.compile(r"preparad", re.IGNORECASE)
TO_UNIT = {("g", "g"): 1.0, ("kg", "g"): 1000.0, ("ml", "ml"): 1.0, ("L", "ml"): 1000.0}
MAX_KCAL_PER_100 = 900.0
MAX_MACRO_PER_100 = 100.0


@dataclass
class ProductRecord:
    sheet_name: str
    columns: dict[str, Any]
    confirmed: bool


def _number(value: Any) -> float | None:
    return float(value) if isinstance(value, int | float) else None


def _without_brand(name: str, *brands: Any) -> str:
    """The brand lives in its own column, so a name that repeats it drops it (decided by the
    user 2026-11-20): "Tocino Chimex" is "Tocino", brand Chimex. Both the sheet's spelling and
    the normalized one are removed. A name that starts with its brand is the product's own name
    ("Buenatole vainilla") and stays whole."""
    found = sorted({str(b) for b in brands if b}, key=len, reverse=True)
    if any(name.lower().startswith(b.lower()) for b in found):
        return name
    out = name
    for brand in found:
        out = re.sub(rf"(?i)\s{re.escape(brand)}(?=\s|$)", " ", out)
    out = " ".join(out.split())
    return out or name


def _without_the_liquid(cols: dict[str, Any], liquid: dict[str, Any], line: Line) -> None:
    """A label valued per mass prepared with a liquid the user replaces with another (D11):
    the batch the label describes is one package plus `liquid_g`, and the package alone is that
    batch less the liquid, at the liquid's values per 100 g from a reference database. The
    product becomes the package as sold, and the user logs the real liquid as its own intake."""
    unknown = set(liquid) - {"liquid_g", "kcal", "protein_g", "carbs_g"}
    if unknown:
        line.decide(f"prepared_with: unknown keys {sorted(unknown)}")
        return
    package = cols["package_quantity"]
    if cols["basis_unit"] != "g" or not isinstance(package, int | float) or package <= 0:
        line.decide("prepared_with needs a label basis in g and a package_quantity in g")
        return
    liquid_g = liquid.get("liquid_g")
    if not isinstance(liquid_g, int | float) or liquid_g <= 0:
        line.decide("prepared_with needs liquid_g, a positive mass")
        return
    batch_g = package + liquid_g
    for n in ("kcal", "protein_g", "carbs_g"):
        label = cols[n]
        if label is None:
            continue
        per_100 = liquid.get(n)
        if not isinstance(per_100, int | float) or per_100 < 0:
            line.decide(f"prepared_with needs the liquid's {n} per 100 g")
            return
        alone = label * batch_g / cols["basis_quantity"] - liquid_g * per_100 / 100
        if alone < 0:
            line.decide(f"{n} of the package alone is {alone:.1f}: the label cannot include "
                        "that much liquid")  # fmt: skip
            return
        line.change(n, label, alone)
        cols[n] = alone
    line.change("basis without the liquid", f"{cols['basis_quantity']:g} g prepared",
                f"{package:g} g as sold")  # fmt: skip
    cols["basis_quantity"], cols["basis_state"], cols["yield_ratio"] = package, "as_sold", None


def transform(rows: list[Row], overrides: Overrides) -> tuple[list[ProductRecord], list[Line]]:
    records: list[ProductRecord] = []
    lines: list[Line] = []
    for row in rows:
        v = row.values
        name = v["Producto"]
        line = Line(row.ref, name or "(blank row)")
        lines.append(line)
        if name is None:
            line.action = "dropped"
            line.defect("D16")
            continue
        decision = overrides.products.get(name, {})
        if decision.get("drop"):
            line.action = "dropped"
            line.decisions.append("dropped by the overrides")
            continue
        brand = v["Marca"]
        brand_out = None if brand is None or str(brand) in NO_BRAND else str(brand)
        if brand_out in overrides.brands:
            brand_out = overrides.brands[brand_out]
            line.defect("D15")
        cols: dict[str, Any] = {
            "name": decision.get("name", _without_brand(name, brand, brand_out))
        }
        line.change("name", name, cols["name"])
        cols["brand"] = decision.get("brand", brand_out)  # a brand the sheet lacked
        line.change("brand", brand, cols["brand"])

        category = CATEGORY.get(v["Categoría"])
        if category is None:
            line.decide(f"category {v['Categoría']!r} is not one of {sorted(CATEGORY)}")
        cols["category"] = decision.get("category", category)
        line.change("category", v["Categoría"], cols["category"])

        unit = UNIT.get(v["Unidad"])
        cols["unit"] = decision.get("unit", unit)
        line.change("unit", v["Unidad"], cols["unit"])
        if cols["unit"] is None:
            line.decide(f"unit {v['Unidad']!r} is not g, ml or pza")

        basis = BASIS.match(str(v["Base"] or ""))
        if basis:
            cols["basis_quantity"], cols["basis_unit"] = float(basis[1]), UNIT[basis[2]]
        cols["basis_quantity"] = decision.get("basis_quantity", cols.get("basis_quantity"))
        cols["basis_unit"] = decision.get("basis_unit", cols.get("basis_unit"))
        if cols["basis_quantity"] is None or cols["basis_unit"] is None:
            line.decide(f"basis {v['Base']!r} is not a quantity in g, ml or pza: give "
                        "basis_quantity and basis_unit")  # fmt: skip
        line.change("basis", v["Base"], f"{cols['basis_quantity']} {cols['basis_unit']}")

        for out, col in (
            ("kcal", "Kcal"),
            ("protein_g", "Proteína (g)"),
            ("carbs_g", "Carbos (g)"),
        ):
            cols[out] = _number(v[col])  # blank is unknown, a typed 0 stays 0 (D12)
            if v[col] is None:
                line.defect("D12")
        cols["fat_g"] = None  # never tracked (R4.10)

        source_text = str(v["Fuente"] or "")
        m = SOURCE_TEXT.match(source_text)
        source = SOURCE.get(m[1]) if m else None
        detail = m[2] if m else None
        if detail:
            line.defect("D13")
        cols["source"] = decision.get("source", source)
        cols["source_detail"] = decision.get("source_detail", detail)
        if cols["source"] is None:
            line.decide(f"source {source_text!r} is not Etiqueta, Estimado or Genérico")
        line.change("source", source_text, f"{cols['source']} ({cols['source_detail']})"
                    if cols["source_detail"] else cols["source"])  # fmt: skip

        notes = str(v["Notas"] or "")
        presentation = str(v["Presentación"] or "")
        package = None
        pm = PACKAGE.match(presentation)
        if pm and cols["unit"] in ("g", "ml") and (pm[2], cols["unit"]) in TO_UNIT:
            package = float(pm[1]) * TO_UNIT[(pm[2], cols["unit"])]
            if presentation.startswith("~") or "(" in presentation:
                line.defect("D14")
        cols["package_quantity"] = decision.get("package_quantity", package)
        if v["Presentación"] is not None:
            line.change("package_quantity", presentation, cols["package_quantity"])

        # The basis state and yield: as sold unless a pattern or the user says otherwise (D11).
        state, yield_ratio = "as_sold", None
        rendimiento = v["Rendimiento"]
        ratio = _number(rendimiento)
        if ratio is None and isinstance(rendimiento, str):
            pct = PERCENT.match(rendimiento.strip())
            ratio = float(pct[1]) / 100 if pct else None
        if ratio is not None and ratio != 1.0:
            line.defect("D11")
            yield_ratio = ratio
            if THAWED.search(notes):
                state = "thawed"
            elif "basis_state" not in decision:
                line.decide(f"yield {rendimiento!r} without a stated basis: give basis_state "
                            "(thawed or prepared) and confirm yield_ratio")  # fmt: skip
        prepared_with = decision.get("prepared_with")
        if PREPARED.search(notes) or PREPARED.search(str(v["Base"] or "")):
            line.defect("D11")
            if prepared_with is None and (
                "basis_state" not in decision or "yield_ratio" not in decision
            ):
                line.decide("valued prepared but stocked dry: give basis_state = prepared and "
                            "yield_ratio (prepared per as sold)")  # fmt: skip
        cols["basis_state"] = decision.get("basis_state", state)
        cols["yield_ratio"] = decision.get("yield_ratio", yield_ratio)
        if cols["basis_state"] != "as_sold" or cols["yield_ratio"] is not None:
            line.change("basis_state/yield", rendimiento,
                        f"{cols['basis_state']} / {cols['yield_ratio']}")  # fmt: skip

        cols["density_g_per_ml"] = decision.get("density_g_per_ml")
        if prepared_with is not None:
            _without_the_liquid(cols, prepared_with, line)

        # A product counted in pieces needs a piece weight (R4.9): always the user's to confirm.
        suggested = None
        for pattern, text in ((PIECE_EACH, notes), (PIECE_TEXT, presentation),
                              (PIECE_APPROX, presentation)):  # fmt: skip
            found = pattern.search(text)
            if found:
                suggested = float(found[1])
                break
        cols["piece_weight_g"] = decision.get("piece_weight_g")
        if "piece" in (cols["unit"], cols["basis_unit"]):
            line.defect("D19")
            if cols["piece_weight_g"] is None:
                hint = (
                    f" (the sheet suggests {suggested:g} g)"
                    if suggested
                    else " (none in the sheet)"
                )
                line.decide(f"piece_weight_g for a product counted in pieces{hint}")
            else:
                line.change("piece_weight_g", None, cols["piece_weight_g"])

        # A decision must be a usable value: a yield, weight or size of 0 would lose quantities.
        for key in ("yield_ratio", "piece_weight_g", "density_g_per_ml", "package_quantity",
                    "basis_quantity"):  # fmt: skip
            value = cols.get(key)
            if value is not None and not (isinstance(value, int | float) and value > 0):
                line.decide(f"{key} must be a positive number, not {value!r}")

        # Sane bounds per 100 g (R4.5).
        mass = None
        if cols["basis_unit"] == "g":
            mass = cols["basis_quantity"]
        elif cols["basis_unit"] == "ml":
            mass = cols["basis_quantity"] * (cols["density_g_per_ml"] or 1.0)
        elif cols["basis_unit"] == "piece" and cols["piece_weight_g"]:
            mass = cols["basis_quantity"] * cols["piece_weight_g"]
        if mass:
            for n, limit in (("kcal", MAX_KCAL_PER_100), ("protein_g", MAX_MACRO_PER_100),
                             ("carbs_g", MAX_MACRO_PER_100)):  # fmt: skip
                if cols[n] is not None and 100 * cols[n] / mass > limit:
                    line.decide(f"{n} is {100 * cols[n] / mass:.0f} per 100 g, above {limit:g}")

        confirmed = overrides.sign_off_all and name not in overrides.keep_proposed
        records.append(ProductRecord(name, cols, confirmed))
    return records, lines
