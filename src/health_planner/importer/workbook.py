"""Rows of the exported workbooks, each with its tab and row number for the report (R4.4).

Only the tabs §4.1 imports are read: Productos and Inventario's detail from Despensa, Dieta and
Composición Corporal from Registro. Values are the cached results of formulas (data_only).
"""

from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

import openpyxl

PRODUCT_COLUMNS = (
    "Producto", "Marca", "Categoría", "Unidad", "Base", "Kcal", "Proteína (g)", "Carbos (g)",
    "Fuente", "Presentación", "Rendimiento", "Notas",
)  # fmt: skip
DIET_COLUMNS = (
    "Fecha", "Semana", "Fase", "Tipo de día", "Kcal consumidas", "Meta kcal", "Diferencia kcal",
    "Proteína (g)", "Meta proteína (g)", "Diferencia proteína", "Notas",
)  # fmt: skip
BODY_COLUMNS = (
    "Fecha", "Semana", "Peso (kg)", "% Grasa", "% Músculo", "Grasa visceral", "Peso prom 7d",
    "% Grasa prom 7d", "Condición", "Notas",
)  # fmt: skip
INVENTORY_COLUMNS = (
    "Producto", "Cantidad", "Unidad", "Detalle", "Kcal disponibles", "Proteína disponible (g)",
    "Categoría",
)  # fmt: skip


class WorkbookError(Exception):
    """The export does not have the shape the import was written for."""


@dataclass(frozen=True)
class Row:
    tab: str
    number: int  # 1-based, as the sheet shows it
    values: dict[str, Any]

    @property
    def ref(self) -> str:
        return f"{self.tab}!{self.number}"


def _blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def read_tab(path: Path, tab: str, columns: tuple[str, ...]) -> list[Row]:
    """Every row after the header, blanks included (the report lists them, D16)."""
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    if tab not in wb.sheetnames:
        raise WorkbookError(f"{path.name} has no tab {tab!r}")
    rows = list(wb[tab].iter_rows(values_only=True))
    wb.close()
    if not rows:
        raise WorkbookError(f"{tab} is empty")
    header = tuple(str(v).strip() if v is not None else "" for v in rows[0])[: len(columns)]
    if header != columns:
        raise WorkbookError(f"{tab} header is {header}, expected {columns}")
    out = []
    for number, raw in enumerate(rows[1:], start=2):
        padded = tuple(raw) + (None,) * (len(columns) - len(raw))
        values = {
            c: (None if _blank(v) else v)
            for c, v in zip(columns, padded[: len(columns)], strict=True)
        }
        out.append(Row(tab, number, values))
    # Trailing blank rows are the sheet's empty grid, not data: drop them, keep inner blanks.
    while out and all(v is None for v in out[-1].values.values()):
        out.pop()
    return out


def as_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return None
