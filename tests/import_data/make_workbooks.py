"""Synthetic Despensa and Registro exports for the import test (R4.6).

Invented values, the real column layout, and at least one row per defect class of §4.5:
D4 (a 0 kcal day, a day without a weigh-in), D5 (a target change shown by one type a day
later), D7, D9, D11 (a yield with a stated thawed basis, one without, a product valued
prepared, and one valued prepared with a liquid the user replaces), D12 (blank carbohydrates),
D13 (a source qualifier), D14 (an approximate presentation), D15 (a brand spelling, a name that
repeats its brand, and condition wordings), D16 (a blank row), D18 (a second weight in a note)
and D19 (products counted in pieces). Inventario, a reminder for the recount only (D10, R4.7),
has a product on two rows, one sold out and a row naming no product.

    python tests/import_data/make_workbooks.py OUT_DIR

After changing the importer on purpose, regenerate expected_report.md with a dry run of these
workbooks, overrides_synthetic.toml and a copy of recount_synthetic.csv (the user's counts, filled
in), and review the diff like a vector change.
"""

import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import openpyxl

from health_planner.importer.workbook import (
    BODY_COLUMNS,
    DIET_COLUMNS,
    INVENTORY_COLUMNS,
    PRODUCT_COLUMNS,
)

PRODUCTS: list[list[Any]] = [
    ["Leche prueba", "Marca A", "Base", "ml", "100 ml", 47, 5.4, 5.1, "Etiqueta", "1000 ml", 1, ""],
    ["Huevo prueba", None, "Base", "pza", "1 pza", 77, 6.8, 0.5, "Estimado (pesado)",
     "~16 pza por kg", 1, "~61 g c/u con cáscara"],
    ["Camarón prueba Marca B", "Marca B", "Base", "g", "100 g", 68, 17, None, "Etiqueta", "454 g",
     "~50%", "Los valores los aplico por 100 g descongelado"],
    ["Tilapia prueba", "Marca B", "Base", "g", "100 g", 70.8, 17.7, 0, "Etiqueta", "500 g", 0.8,
     "Congelada con agua"],
    ["Gelatina prueba", "Marca C", "Base", "g", "100 g", 41.3, 4.4, None, "Etiqueta", "20 g", 1,
     "Dato de la porción preparada"],
    ["Gelatina leche prueba", "Marca C", "Base", "g", "100 g", 40, 4, None, "Etiqueta", "20 g", 1,
     "Dato de la porción preparada con leche descremada"],
    ["Pan prueba", "Marca D de Mateo", "Base", "g", "100 g", 265.5, 9.76, None,
     "Etiqueta (por rebanada)", "~610 g", 1, ""],
    [None, None, None, None, None, None, None, None, None, None, None, None],
    ["Limón prueba", None, "Base", "pza", "1 pza", 7, 0.1, 2, "Genérico (jugo)", None, 1, ""],
    ["Pastel prueba", "Marca D de San Mateo", "Ocasional", "g", "100 g", 380, 5, None, "Estimado",
     None, 1, ""],
]  # fmt: skip

INVENTORY: list[list[Any]] = [  # product, quantity, unit, detail
    ["Leche prueba", 2000, "ml", "2 cartones"],
    ["Huevo prueba", 12, "pza", "12 piezas"],
    ["Camarón prueba Marca B", 0, "g", "Se acabó"],
    ["Pan prueba", 300, "g", "Medio paquete"],
    ["Pan prueba", 610, "g", "Paquete cerrado"],
    ["Pastel prueba", 0, "g", None],
    ["Arroz prueba", 1000, "g", "1 kg"],
]

DIET = [  # date, type, kcal, meta kcal, protein, meta protein
    ("2026-08-13", "Cardio", 2214, 2500, 181, 170),
    ("2026-08-14", "Fuerza", 2468, 2600, 174, 170),
    ("2026-08-15", "Descanso", 0, 2200, 0, 170),
    ("2026-08-16", "Fuerza", 2580, 2500, 172, 170),
    ("2026-08-17", "Cardio", 2390, 2400, 171, 170),
    ("2026-08-18", "Fuerza+Cardio", 2650, 2600, 176, 175),
]

BODY = [  # date, weight, fat, muscle, visceral, condition, note
    ("2026-08-13", 89.9, 25.8, 37.0, 10, "Ayunas post-baño", "Línea base"),
    ("2026-08-14", 89.1, 26.2, 36.8, 10, "Ayunas post-baño, con resfriado", ""),
    ("2026-08-15", None, None, None, None, "Sin medición (fuera de casa)", ""),
    ("2026-08-16", 87.8, 26.9, 36.0, 10, "Ayunas post-baño (otra superficie)",
     "Después de la 1a medición (88.1 / 27.0 / 35.9 / 10); se usa la 2a"),
    ("2026-08-17", 88.0, 26.8, 36.1, 10, "Ayunas post-baño", "La báscula del gym marcó 89.0 kg"),
]  # fmt: skip


def _date(text: str) -> datetime:
    return datetime.fromisoformat(text)


def write(out: Path) -> tuple[Path, Path]:
    out.mkdir(parents=True, exist_ok=True)
    despensa = openpyxl.Workbook()
    ws = despensa.active
    assert ws is not None
    ws.title = "Productos"
    ws.append(list(PRODUCT_COLUMNS))
    for row in PRODUCTS:
        ws.append(row)
    inventory = despensa.create_sheet("Inventario")
    inventory.append(list(INVENTORY_COLUMNS))
    for product, quantity, unit, detail in INVENTORY:
        inventory.append([product, quantity, unit, detail, None, None, None])
    despensa_path = out / "despensa_synthetic.xlsx"
    despensa.save(despensa_path)

    registro = openpyxl.Workbook()
    dieta = registro.active
    assert dieta is not None
    dieta.title = "Dieta"
    dieta.append(list(DIET_COLUMNS))
    for d, kind, kcal, meta_kcal, protein, meta_protein in DIET:
        dieta.append([_date(d), 1, 1, kind, kcal, meta_kcal, kcal - meta_kcal, protein,
                      meta_protein, protein - meta_protein, ""])  # fmt: skip
    comp = registro.create_sheet("Composición Corporal")
    comp.append(list(BODY_COLUMNS))
    for d, weight, fat, muscle, visceral, condition, note in BODY:
        comp.append([_date(d), 1, weight, fat, muscle, visceral, None, None, condition, note])
    registro_path = out / "registro_synthetic.xlsx"
    registro.save(registro_path)
    return despensa_path, registro_path


if __name__ == "__main__":
    write(Path(sys.argv[1]))
