"""The user's decisions (requirements §4.4), one TOML file in the private data repository.

Every key is a sheet's product name, a condition's wording or a date, so a decision reads next
to the row it settles. Unknown keys are an error: a typo must not be silently ignored.
"""

import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PRODUCT_KEYS = {
    "source", "source_detail", "category", "unit", "basis_quantity", "basis_unit", "basis_state",
    "package_quantity", "piece_weight_g", "density_g_per_ml", "yield_ratio", "name", "drop",
    "prepared_with", "brand",
}  # fmt: skip


class OverridesError(Exception):
    pass


@dataclass(frozen=True)
class Overrides:
    protein_ceiling_g: float | None = None
    sign_off_all: bool = False  # the report reviewed as a whole: products import confirmed (I6)
    keep_proposed: frozenset[str] = frozenset()
    brands: dict[str, str | None] = field(default_factory=dict)
    products: dict[str, dict[str, Any]] = field(default_factory=dict)
    conditions: dict[str, str | None] = field(default_factory=dict)  # None: not a measurement
    extra_measurements: dict[str, list[dict[str, Any]]] = field(default_factory=dict)  # D18
    counting: dict[str, int] = field(default_factory=dict)  # date -> index of the one that counts


def load(path: Path | None) -> Overrides:
    if path is None:
        return Overrides()
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    known = {
        "protein_ceiling_g", "sign_off_all", "keep_proposed", "brands", "products", "conditions",
        "extra_measurements", "counting",
    }  # fmt: skip
    unknown = set(data) - known
    if unknown:
        raise OverridesError(f"unknown sections: {sorted(unknown)}")
    products = data.get("products", {})
    for name, decision in products.items():
        bad = set(decision) - PRODUCT_KEYS
        if bad:
            raise OverridesError(f"product {name!r}: unknown keys {sorted(bad)}")
    conditions = {k: (v or None) for k, v in data.get("conditions", {}).items()}
    return Overrides(
        protein_ceiling_g=data.get("protein_ceiling_g"),
        sign_off_all=bool(data.get("sign_off_all", False)),
        keep_proposed=frozenset(data.get("keep_proposed", [])),
        brands={k: (v or None) for k, v in data.get("brands", {}).items()},
        products=products,
        conditions=conditions,
        extra_measurements=data.get("extra_measurements", {}),
        counting={k: int(v) for k, v in data.get("counting", {}).items()},
    )
