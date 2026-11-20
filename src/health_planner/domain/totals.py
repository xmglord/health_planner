"""What a day's total is (architecture section 3; requirements R1.1, R3.7, R4.12; I1, I4, I5)."""

from dataclasses import dataclass, field

from health_planner.domain.errors import DomainError
from health_planner.domain.units import (
    Assumption,
    ProductConversions,
    Quantity,
    convert,
    free_item_mass_g,
)

CORE_NUTRIENTS: tuple[str, ...] = ("kcal", "protein_g", "fat_g", "carbs_g")
LABEL_NUTRIENTS: tuple[str, ...] = (
    "saturated_fat_g",
    "trans_fat_g",
    "sugars_g",
    "added_sugars_g",
    "fiber_g",
    "sodium_mg",
)
NUTRIENTS: tuple[str, ...] = CORE_NUTRIENTS + LABEL_NUTRIENTS
MEASURED: frozenset[str] = frozenset({"weighed", "label_portion"})
ESTIMATED: frozenset[str] = frozenset({"estimated_photo", "estimated_description"})

Nutrients = dict[str, float | None]


@dataclass(frozen=True)
class Product:
    conversions: ProductConversions
    nutrients: Nutrients  # per basis; None where unknown (I4)


@dataclass(frozen=True)
class ProductItem:
    product: Product
    quantity: Quantity
    provenance: str


@dataclass(frozen=True)
class FreeItem:
    quantity: Quantity
    provenance: str
    nutrients: Nutrients = field(default_factory=dict)


Item = ProductItem | FreeItem


@dataclass(frozen=True)
class Target:
    kcal: float
    protein_g: float
    protein_g_max: float


@dataclass(frozen=True)
class NutrientTotal:
    value: float | None
    coverage_pct: float | None


@dataclass(frozen=True)
class DayTotal:
    totals: dict[str, NutrientTotal]
    energy_measured_kcal: float
    energy_estimated_kcal: float
    remaining_kcal: float | None
    remaining_protein_g: float | None
    remaining_protein_g_to_max: float | None
    assumptions: tuple[tuple[Assumption, int], ...]  # (code, index of the entry it applies to)


def _check_provenance(provenance: str) -> None:
    if provenance not in MEASURED | ESTIMATED:
        raise DomainError("invalid_argument", f"unknown provenance {provenance!r}")


def item_values(item: Item) -> tuple[Nutrients, float, tuple[Assumption, ...]]:
    """An entry's nutrients (None where unknown), its mass in grams, and the defaults used."""
    _check_provenance(item.provenance)
    if isinstance(item, FreeItem):
        if item.provenance not in ESTIMATED:
            raise DomainError("invalid_argument", "a free item is always an estimate (R1.7)")
        if set(item.nutrients) - set(CORE_NUTRIENTS):
            raise DomainError("invalid_argument", "a free item estimates the core nutrients only")
        mass_g, notes = free_item_mass_g(item.quantity)
        return {n: item.nutrients.get(n) for n in NUTRIENTS}, mass_g, notes
    c = convert(item.product.conversions, item.quantity)
    scale = c.basis_quantity / item.product.conversions.basis_quantity
    values: Nutrients = {}
    for n in NUTRIENTS:
        per_basis = item.product.nutrients.get(n)
        values[n] = None if per_basis is None else per_basis * scale
    return values, c.mass_g, c.assumptions


def day_total(items: list[Item], target: Target | None) -> DayTotal:
    """Totals, coverage, measured against estimated energy, and what remains, all unrounded."""
    sums = dict.fromkeys(NUTRIENTS, 0.0)
    known_mass = dict.fromkeys(NUTRIENTS, 0.0)
    known = dict.fromkeys(NUTRIENTS, False)
    measured = estimated = 0.0
    all_mass = 0.0
    assumptions: list[tuple[Assumption, int]] = []
    for index, item in enumerate(items):
        values, mass_g, notes = item_values(item)
        assumptions.extend((code, index) for code in notes)
        all_mass += mass_g
        for n in NUTRIENTS:
            v = values[n]
            if v is not None:
                sums[n] += v
                known[n] = True
                known_mass[n] += mass_g
        kcal = values["kcal"] or 0.0
        if item.provenance in MEASURED:
            measured += kcal
        else:
            estimated += kcal

    # Nothing eaten is 0 with undefined coverage; eaten but unknown is None, never 0 (R3.7).
    totals: dict[str, NutrientTotal] = {}
    for n in NUTRIENTS:
        value = sums[n] if (known[n] or not items) else None
        coverage = 100 * known_mass[n] / all_mass if all_mass else None
        totals[n] = NutrientTotal(value, coverage)

    kcal_total = totals["kcal"].value
    protein_total = totals["protein_g"].value
    remaining_kcal: float | None = None
    remaining_protein: float | None = None
    remaining_to_max: float | None = None
    if target is not None:  # None until a target set covers the day
        if kcal_total is not None:
            remaining_kcal = target.kcal - kcal_total
        if protein_total is not None:
            remaining_protein = target.protein_g - protein_total
            remaining_to_max = target.protein_g_max - protein_total
    return DayTotal(
        totals=totals,
        energy_measured_kcal=measured,
        energy_estimated_kcal=estimated,
        remaining_kcal=remaining_kcal,
        remaining_protein_g=remaining_protein,
        remaining_protein_g_to_max=remaining_to_max,
        assumptions=tuple(assumptions),
    )
