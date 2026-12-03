"""Quantities, units and states (architecture section 3, I3; requirements R1.15, R1.16, R3.5).

Pure functions over plain values, so the same rules can be checked against the shared test
vectors and, later, implemented again in the Android client.
"""

import math
from dataclasses import dataclass
from typing import Literal

from health_planner.domain.errors import DomainError

Unit = Literal["g", "ml", "piece", "package", "tbsp", "tsp", "cup"]
BaseUnit = Literal["g", "ml", "piece"]
State = Literal["as_sold", "thawed", "prepared"]
Assumption = Literal["density_defaulted", "yield_defaulted"]

UNITS: frozenset[str] = frozenset({"g", "ml", "piece", "package", "tbsp", "tsp", "cup"})
STATES: frozenset[str] = frozenset({"as_sold", "thawed", "prepared"})
HOUSEHOLD_ML: dict[str, float] = {"tbsp": 15.0, "tsp": 5.0, "cup": 240.0}
MAX_ITEM_G = 5000.0
MAX_MOVEMENT_G = 50000.0  # one stock movement: a purchase can be a 10 kg sack (R3.14)
MEASURED_PIECE_RATIO = (0.5, 2.0)  # grams a piece, as multiples of the piece weight (R2.18)


def round_half_up(x: float, step: float = 1.0) -> float:
    """Half up to a multiple of step, the same in every language: floor(x / step + 0.5) * step.
    Python's round() sends ties to the even neighbour, so it is not used (R3.2)."""
    return math.floor(x / step + 0.5) * step


DEFAULT_DENSITY_G_PER_ML = 1.0
DEFAULT_YIELD = 1.0


@dataclass(frozen=True)
class Quantity:
    value: float
    unit: str
    state: str | None = None


@dataclass(frozen=True)
class ProductConversions:
    """The fields of a product that conversions read."""

    unit: BaseUnit
    basis_quantity: float
    basis_unit: BaseUnit
    basis_state: State
    piece_weight_g: float | None = None
    density_g_per_ml: float | None = None
    yield_ratio: float | None = None
    package_quantity: float | None = None


@dataclass(frozen=True)
class Conversion:
    basis_quantity: float  # in the basis unit and state: what nutrients scale by
    mass_g: float  # grams as measured: what coverage counts
    stock_quantity: float  # in the product's unit, as sold: what leaves the pantry
    stock_pieces: float | None
    assumptions: tuple[Assumption, ...]


class _Assumptions:
    def __init__(self) -> None:
        self.items: list[Assumption] = []

    def add(self, code: Assumption) -> None:
        if code not in self.items:
            self.items.append(code)


def _validate(q: Quantity) -> None:
    if not q.value > 0:
        raise DomainError("invalid_argument", "a quantity must be positive")
    if q.unit not in UNITS:
        raise DomainError("invalid_argument", f"unknown unit {q.unit!r}")
    if q.state is not None and q.state not in STATES:
        raise DomainError("invalid_argument", f"unknown state {q.state!r}")


def _density(p: ProductConversions | None, notes: _Assumptions) -> float:
    if p is not None and p.density_g_per_ml is not None:
        return p.density_g_per_ml
    notes.add("density_defaulted")
    return DEFAULT_DENSITY_G_PER_ML


def _normalize(p: ProductConversions | None, value: float, unit: str) -> tuple[float, str]:
    """Household measures become millilitres; packages become the product's unit."""
    if unit in HOUSEHOLD_ML:
        return value * HOUSEHOLD_ML[unit], "ml"
    if unit == "package":
        if p is None or p.package_quantity is None:
            raise DomainError("unit_not_convertible", "package without a package size")
        return value * p.package_quantity, p.unit
    return value, unit


def _grams(p: ProductConversions | None, value: float, unit: str, notes: _Assumptions) -> float:
    if unit == "g":
        return value
    if unit == "ml":
        return value * _density(p, notes)
    if unit == "piece":
        if p is None or p.piece_weight_g is None:
            raise DomainError("unit_not_convertible", "pieces without a piece weight")
        return value * p.piece_weight_g
    raise DomainError("invalid_argument", f"unknown unit {unit!r}")


def _from_grams(p: ProductConversions, grams: float, unit: str, notes: _Assumptions) -> float:
    if unit == "g":
        return grams
    if unit == "ml":
        return grams / _density(p, notes)
    if unit == "piece":
        if p.piece_weight_g is None:
            raise DomainError("unit_not_convertible", "pieces without a piece weight")
        return grams / p.piece_weight_g
    raise DomainError("invalid_argument", f"unknown unit {unit!r}")


def _to_unit(
    p: ProductConversions, value: float, unit: str, target: str, notes: _Assumptions
) -> float:
    if unit == target:
        return value
    return _from_grams(p, _grams(p, value, unit, notes), target, notes)


def _yield(p: ProductConversions, notes: _Assumptions) -> float:
    if p.yield_ratio is not None:
        return p.yield_ratio
    notes.add("yield_defaulted")
    return DEFAULT_YIELD


def convert(p: ProductConversions, q: Quantity, max_g: float = MAX_ITEM_G) -> Conversion:
    """One logged quantity of a product, in the three forms the system needs (R3.5)."""
    _validate(q)
    notes = _Assumptions()
    state = q.state or p.basis_state  # an omitted state is the basis state (R1.16)
    if state != p.basis_state and "as_sold" not in (state, p.basis_state):
        raise DomainError("unit_not_convertible", f"no conversion from {state} to {p.basis_state}")

    value, unit = _normalize(p, q.value, q.unit)
    mass_g = _grams(p, value, unit, notes)
    if mass_g > max_g:
        raise DomainError("out_of_range", f"at most {max_g:g} g or ml")

    in_basis_unit = _to_unit(p, value, unit, p.basis_unit, notes)
    if state == p.basis_state:
        basis_quantity = in_basis_unit
        as_sold = in_basis_unit if state == "as_sold" else in_basis_unit / _yield(p, notes)
    else:  # measured as sold; the basis is another state
        basis_quantity = in_basis_unit * _yield(p, notes)
        as_sold = in_basis_unit

    stock = _to_unit(p, as_sold, p.basis_unit, p.unit, notes)
    if p.unit == "piece":
        pieces: float | None = stock
    elif p.piece_weight_g is not None:
        pieces = _grams(p, stock, p.unit, notes) / p.piece_weight_g
    else:
        pieces = None
    return Conversion(basis_quantity, mass_g, stock, pieces, tuple(notes.items))


def convert_measured_pieces(p: ProductConversions, q: Quantity, pieces: float) -> Conversion:
    """Whole pieces eaten and weighed (R2.18): nutrients and mass follow the weight, and the
    pieces leave the pantry, so stock stays in whole pieces instead of the weight over an
    average piece. Only for a product counted in pieces."""
    if p.unit != "piece" or p.piece_weight_g is None:
        raise DomainError("invalid_argument", "pieces go only with a product counted in pieces")
    if not pieces > 0:
        raise DomainError("invalid_argument", "pieces must be positive")
    if q.unit != "g":
        raise DomainError("invalid_argument", "pieces go with the measured weight in grams")
    conversion = convert(p, q)
    per_piece = conversion.mass_g / pieces
    low, high = (r * p.piece_weight_g for r in MEASURED_PIECE_RATIO)
    if not low <= per_piece <= high:
        raise DomainError(
            "out_of_range",
            f"{per_piece:.1f} g a piece is outside {low:g}-{high:g} g; check the pieces and grams",
        )
    return Conversion(
        conversion.basis_quantity, conversion.mass_g, pieces, pieces, conversion.assumptions
    )


def free_item_mass_g(q: Quantity) -> tuple[float, tuple[Assumption, ...]]:
    """A free item has no product: grams, millilitres at 1 g/ml, or a household measure (R3.6)."""
    _validate(q)
    if q.unit in ("piece", "package"):
        raise DomainError(
            "invalid_argument", "a free item is measured in g, ml or a household measure"
        )
    notes = _Assumptions()
    value, unit = _normalize(None, q.value, q.unit)
    mass_g = _grams(None, value, unit, notes)
    if mass_g > MAX_ITEM_G:
        raise DomainError("out_of_range", f"one item is at most {MAX_ITEM_G:g} g or ml")
    return mass_g, tuple(notes.items)
