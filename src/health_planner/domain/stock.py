"""Stock from movements (requirements §2.6, R1.3-R1.5, R3.14, R3.15; I7).

The specification is `stock_move` and `shopping_list` in test_vectors/reference.py; this module
passes the `stock` suite. Stock is in the product's unit, as sold, and never stored: it is the
sum of movements. A write here only decides the movement and the warnings.
"""

import math
from dataclasses import dataclass
from typing import Literal

from health_planner.domain.errors import DomainError
from health_planner.domain.units import MAX_MOVEMENT_G, ProductConversions, Quantity, convert

RECOUNT_SHARE = 0.10  # R1.5
SETTLED_SHARE = 0.10  # R9.48
STATED_PIECE_TOLERANCE = 0.5  # R3.15
EPSILON = 1e-9

StockWarning = Literal["recount_difference", "stated_total_mismatch", "negative_stock"]


@dataclass(frozen=True)
class StockView:
    stock: float
    pieces: float | None
    packages: float | None


@dataclass(frozen=True)
class Move:
    movement: float
    after: StockView
    warnings: tuple[StockWarning, ...]


def stock_view(p: ProductConversions, on_hand: float) -> StockView:
    pieces = None
    if p.unit == "piece":
        pieces = on_hand
    elif p.piece_weight_g is not None:
        grams = on_hand if p.unit == "g" else on_hand * (p.density_g_per_ml or 1.0)
        pieces = grams / p.piece_weight_g
    packages = on_hand / p.package_quantity if p.package_quantity else None
    return StockView(on_hand, pieces, packages)


def as_stock(p: ProductConversions, q: Quantity) -> float:
    """A pantry quantity in the product's unit, as sold, under the movement bound (R3.14).
    Without a state it is as sold: a purchase or a stock-out is what the package says, not
    the basis state an intake defaults to (R3.16)."""
    return convert(
        p, Quantity(q.value, q.unit, q.state or "as_sold"), MAX_MOVEMENT_G
    ).stock_quantity


def _piece(p: ProductConversions) -> float | None:
    if p.unit == "piece":
        return 1.0
    if p.piece_weight_g is None:
        return None
    return p.piece_weight_g if p.unit == "g" else p.piece_weight_g / (p.density_g_per_ml or 1.0)


def _finish(
    p: ProductConversions, on_hand: float, movement: float, warnings: list[StockWarning]
) -> Move:
    after = on_hand + movement
    if after < 0:
        warnings.append("negative_stock")
    return Move(movement, stock_view(p, after), tuple(warnings))


def purchase(
    p: ProductConversions, on_hand: float, quantity: Quantity, stated_total: Quantity | None
) -> Move:
    movement = as_stock(p, quantity)
    warnings: list[StockWarning] = []
    if stated_total is not None:
        stated = as_stock(p, Quantity(stated_total.value, stated_total.unit, "as_sold"))
        piece = _piece(p)
        if stated_total.unit == "piece" and piece is not None:
            tolerance = STATED_PIECE_TOLERANCE * piece
        else:
            tolerance = RECOUNT_SHARE * abs(stated)
        if abs(stated - (on_hand + movement)) > tolerance + EPSILON:
            warnings.append("stated_total_mismatch")
    return _finish(p, on_hand, movement, warnings)


def recount(p: ProductConversions, on_hand: float, counted: Quantity) -> Move:
    if counted.value < 0:
        raise DomainError("invalid_argument", "a count cannot be negative")
    # Zero is a real count, "none left" (R1.5, 2026-11-21): no conversion is needed for it.
    found = (
        0.0 if counted.value == 0 else as_stock(p, Quantity(counted.value, counted.unit, "as_sold"))
    )
    movement = found - on_hand
    piece = _piece(p)
    if (counted.unit == "piece" or p.unit == "piece") and piece is not None:
        threshold = piece
    else:
        threshold = RECOUNT_SHARE * abs(on_hand)
    warnings: list[StockWarning] = []
    if abs(movement) > threshold + EPSILON:
        warnings.append("recount_difference")
    return _finish(p, on_hand, movement, warnings)


def stock_out(p: ProductConversions, on_hand: float, quantity: Quantity | None) -> Move:
    """quantity None means all of it."""
    if quantity is None:
        if on_hand <= 0:
            raise DomainError("invalid_argument", "nothing on hand to take out")
        movement = -on_hand
    else:
        movement = -as_stock(p, quantity)
    return _finish(p, on_hand, movement, [])


def eaten(p: ProductConversions, on_hand: float, taken: float) -> Move:
    """What eating leaves; `taken` is already in the product's unit. A little over the computed
    stock says the package held more than it printed: it leaves zero, not less (R9.48)."""
    over = taken - on_hand
    settled = on_hand > 0 and 0 < over <= SETTLED_SHARE * taken + EPSILON
    return _finish(p, on_hand, -on_hand if settled else -taken, [])


@dataclass(frozen=True)
class ShoppingRow:
    key: int | str
    planned: float
    on_hand: float
    short: float
    packages_to_buy: int | None


def shopping_list(
    needed: dict[int | str, float],
    on_hand: dict[int | str, float],
    packages: dict[int | str, float | None],
) -> list[ShoppingRow]:
    """Planned minus stock per product, in stock units; enough stock is left out (R1.3)."""
    rows = []
    for key in sorted(needed, key=str):
        have = on_hand.get(key, 0.0)
        short = needed[key] - max(have, 0.0)
        if short <= EPSILON:
            continue
        size = packages.get(key)
        count = math.ceil(short / size - EPSILON) if size else None
        rows.append(ShoppingRow(key, needed[key], have, short, count))
    return rows
