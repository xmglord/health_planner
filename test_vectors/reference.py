"""Reference implementation of the shared arithmetic rules (docs/03-requirements.md, section 3).

This module is the specification in executable form, not the product. The backend and, later, the
Android client implement the same rules independently and must reproduce the JSON vectors that
generate.py writes from this module. Keep it short and literal: a reader checks the rules here
against the requirements, so clarity beats speed or reuse.

The catalog is synthetic: values are realistic but invented, so the scenarios and the vectors can
live in the repository and run in CI. The real days they are modelled on stay in the private data
repository.

Run it to print the numbers quoted in docs/03-requirements.md, section 1:

    python3 test_vectors/reference.py
"""

import math
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

# The core four have targets or fill the rest; the others are the remaining fields of the Mexican
# nutrition label (NOM-051), stored and totalled with coverage but never targeted (R4.12).
CORE_NUTRIENTS = ("kcal", "protein_g", "fat_g", "carbs_g")
LABEL_NUTRIENTS = (
    "saturated_fat_g",
    "trans_fat_g",
    "sugars_g",
    "added_sugars_g",
    "fiber_g",
    "sodium_mg",
)
NUTRIENTS = CORE_NUTRIENTS + LABEL_NUTRIENTS
MEASURED = {"weighed", "label_portion"}
ESTIMATED = {"estimated_photo", "estimated_description"}
UNITS = ("g", "ml", "piece", "package", "tbsp", "tsp", "cup")
STATES = ("as_sold", "thawed", "prepared")
# Household measures are fixed conversions to millilitres (architecture section 3, I3).
HOUSEHOLD_ML = {"tbsp": 15, "tsp": 5, "cup": 240}
MAX_ITEM_G = 5000  # sane bound for one item, in grams or millilitres (section 2.1)
MAX_MOVEMENT_G = 50000  # sane bound for one stock movement: a purchase can be a 10 kg sack (R3.14)
SETTLED_SHARE = 0.10  # R9.48
RECOUNT_SHARE = 0.10  # R1.5: a recount difference over 10% of computed stock, or over 1 piece
STATED_PIECE_TOLERANCE = 0.5  # R3.15: a stated count off by a whole piece is reported

# Target estimation (architecture section 5).
TREND_SMOOTHING = 0.10
# A weighed meal of whole pieces: grams per piece outside these multiples of the product's piece
# weight is a slipped digit, not an egg (R2.18).
MEASURED_PIECE_RATIO = (0.5, 2.0)
# The moving average's window, and the fewest weigh-ins a window needs for a rate (R2.20).
AVERAGE_WINDOW_DAYS = (3, 28)
RATE_MIN_WEIGH_INS = 3
WINDOW_DAYS = 28
ENERGY_DENSITY_KCAL_PER_KG = 7700
RATE_PCT_MIN, RATE_PCT_MAX = 0.5, 1.0
PROTEIN_G_PER_KG_MIN, PROTEIN_G_PER_KG_MAX = 1.6, 2.2
KCAL_FLOOR = 1500
FAT_FLOOR_SHARE = 0.20
KCAL_PER_G_FAT = 9
CADENCE_DAYS = 14
MAX_CHANGE_KCAL = 150
PROTEIN_MAX_G_PER_KG = 2.5  # Bilsborough & Mann, 2006: suggested maximum 2-2.5 g/kg/day
PROTEIN_MAX_ENERGY_SHARE = 0.35  # IOM acceptable range 10-35% of energy; > 35% is excessive
KCAL_PER_G_PROTEIN = 4
KCAL_STEP = 50  # the user's targets are multiples of 50 (diet chat, measured 2026-11-20)


class RuleError(Exception):
    """A refusal with one of the closed error codes of section 2.1."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def round_half_up(x: float, step: float = 1) -> float:
    """Round to the nearest multiple of step, ties away from zero for positive values.

    Spelled out because languages disagree: Python's round() and Kotlin's round() send ties to
    the even neighbour, Kotlin's roundToInt() sends them up. floor(x / step + 0.5) is the same
    in every language with IEEE 754 doubles.
    """
    return math.floor(x / step + 0.5) * step


# --- Days ---------------------------------------------------------------------------------------


def diet_day(moment: datetime, zone: str, cutoff: time) -> date:
    """The diet day a moment belongs to (I11): its local date, or the one before until the cutoff
    of the local clock. The clock decides, not elapsed hours, so a time change moves nothing."""
    local = moment.astimezone(ZoneInfo(zone))
    return local.date() - timedelta(days=1) if local.time() < cutoff else local.date()


def period_summary(days: list[dict]) -> dict:
    """The mean of a run of days against the mean of their targets (R9.8). A day counts for a
    nutrient only when both its total and its target are known, and `n` says how many did."""
    out = {}
    for nutrient in ("kcal", "protein_g"):
        known = [d for d in days if d[nutrient] is not None and d[f"target_{nutrient}"] is not None]
        n = len(known)
        mean = sum(d[nutrient] for d in known) / n if n else None
        target = sum(d[f"target_{nutrient}"] for d in known) / n if n else None
        difference = mean - target if mean is not None and target is not None else None
        out[nutrient] = {"mean": mean, "target": target, "difference": difference, "n": n}
    return out


# --- Catalog ------------------------------------------------------------------------------------


@dataclass
class Product:
    name: str
    unit: str  # how quantities are logged and stock is kept: g, ml, piece
    basis_quantity: float
    basis_unit: str
    values: dict  # per basis; a missing key is unknown (I4)
    basis_state: str = "as_sold"
    source: str = "label"
    piece_weight_g: float | None = None
    density_g_per_ml: float | None = None
    yield_ratio: float | None = None  # as sold -> basis_state
    package_quantity: float | None = None  # in the product's unit
    category: str = "staple"


def v(kcal, p, f, c):
    return {"kcal": kcal, "protein_g": p, "fat_g": f, "carbs_g": c}


def label(sat, trans, sugars, added, fiber, sodium_mg):
    """The rest of a NOM-051 label. Most synthetic products leave it unknown, as imports will."""
    return {
        "saturated_fat_g": sat,
        "trans_fat_g": trans,
        "sugars_g": sugars,
        "added_sugars_g": added,
        "fiber_g": fiber,
        "sodium_mg": sodium_mg,
    }


CATALOG = {
    "egg": Product(
        "Egg", "g", 100, "g", v(143, 12.6, 9.5, 0.7), piece_weight_g=60, package_quantity=1800
    ),
    "bacon": Product(
        "Bacon",
        "g",
        100,
        "g",
        v(420, 12, 40, 1) | label(14, 0.2, 1, 0, 0, 1500),
        package_quantity=250,
    ),
    "linseed_bread": Product(
        "Linseed bread",
        "g",
        100,
        "g",
        v(260, 11, 6, 40) | label(1, 0, 4, 3, 8, 450),
        package_quantity=600,
    ),
    "tuna": Product(
        "Tuna in water, drained", "g", 100, "g", v(110, 25, 1, 0), package_quantity=140
    ),
    "monterey": Product(
        "Monterey Jack cheese", "g", 100, "g", v(370, 24, 30, 1), package_quantity=400
    ),
    "milk": Product(
        "Lactose-free milk",
        "ml",
        100,
        "ml",
        v(47, 3.2, 1.5, 4.8),
        density_g_per_ml=1.03,
        package_quantity=1000,
    ),
    "shake": Product("Protein shake", "piece", 1, "piece", v(160, 30, 2, 6), piece_weight_g=330),
    "boneless": Product(
        "Spicy boneless chicken, frozen", "g", 100, "g", v(230, 15, 12, 16), package_quantity=700
    ),
    "nuggets": Product(
        "Chicken nuggets, frozen", "g", 100, "g", v(250, 14, 14, 18), package_quantity=600
    ),
    "burger": Product(
        "Bacon burger patty",
        "g",
        100,
        "g",
        v(190, 13, 15, 2),
        piece_weight_g=113,
        package_quantity=678,
    ),
    "bun": Product(
        "Burger bun", "g", 100, "g", v(280, 9, 5, 50), piece_weight_g=62, package_quantity=496
    ),
    "yogurt": Product(
        "Strawberry yogurt",
        "g",
        100,
        "g",
        v(95, 3.5, 2.5, 15) | label(1.6, 0.1, 14, 10, 0, 50),
        package_quantity=1000,
    ),
    "surimi": Product("Imitation crab", "g", 100, "g", v(95, 7, 1, 15), package_quantity=250),
    "shrimp": Product(
        "Shrimp, frozen",
        "g",
        100,
        "g",
        v(85, 20, 0.5, 0),
        basis_state="thawed",
        yield_ratio=0.85,
        package_quantity=900,
    ),
    "rotisserie": Product(
        "Rotisserie chicken, skin on, boneless",
        "g",
        100,
        "g",
        v(200, 27, 10, 0),
        basis_state="prepared",
        source="generic",
        category="occasional",
    ),
    "popcorn": Product(
        "Microwave popcorn",
        "g",
        100,
        "g",
        v(520, 8, 30, 55),
        package_quantity=80,
        category="occasional",
    ),
    "jerky_snack": Product(
        "Spicy beef jerky", "g", 100, "g", v(300, 40, 8, 15), category="occasional"
    ),
    # Sugar-free gum: the label gives energy and carbohydrate only, so protein and fat are unknown.
    "gum": Product(
        "Sugar-free gum", "g", 100, "g", {"kcal": 150, "carbs_g": 60}, category="occasional"
    ),
    "melon": Product("Cantaloupe", "g", 100, "g", v(34, 0.8, 0.2, 8), source="generic"),
    "lager": Product(
        "Lager beer",
        "ml",
        100,
        "ml",
        v(43, 0.5, 0, 3.6),
        density_g_per_ml=1.01,
        source="generic",
        category="occasional",
    ),
    "dark_lager": Product(
        "Dark lager beer",
        "ml",
        100,
        "ml",
        v(50, 0.6, 0, 4.5),
        density_g_per_ml=1.01,
        source="generic",
        category="occasional",
    ),
    "salsa_macha": Product(
        "Salsa macha", "g", 100, "g", v(640, 6, 66, 8), source="generic", density_g_per_ml=0.92
    ),
    # A liquid logged in millilitres whose label gives no density: converts at 1 g/ml (R1.15).
    "kombucha": Product(
        "Kombucha", "ml", 100, "ml", v(20, 0, 0, 5), package_quantity=473, category="occasional"
    ),
    # Added during the scenarios through propose_product and confirm_product (I6).
    # Counted in pieces, labelled per 100 g: an egg or a tortilla as the real catalog keeps them.
    "tortilla": Product(
        "Corn tortilla", "piece", 100, "g", v(218, 5.7, 2.9, 44.6), piece_weight_g=30
    ),
    "donut": Product(
        "Filled donut",
        "piece",
        1,
        "piece",
        v(390, 5, 20, 48),
        piece_weight_g=99,
        source="third_party_db",
        category="one_off",
    ),
    # Meat is weighed raw (the user, 2026-11-20), so the reference values are for the raw cut.
    "ribeye": Product(
        "Rib eye, raw", "g", 100, "g", v(290, 24, 21, 0), source="generic", category="one_off"
    ),
}


# --- Unit and state conversion (I3, R1.15, R1.16) -----------------------------------------------


def _normalize(p: Product | None, qty: float, unit: str) -> tuple[float, str]:
    """Household measures to millilitres, packages to the product's unit."""
    if unit in HOUSEHOLD_ML:
        return qty * HOUSEHOLD_ML[unit], "ml"
    if unit == "package":
        if p is None or p.package_quantity is None:
            raise RuleError("unit_not_convertible", "package without package_quantity")
        return qty * p.package_quantity, p.unit
    return qty, unit


def _density(p: Product | None, assumptions: list) -> float:
    if p is not None and p.density_g_per_ml is not None:
        return p.density_g_per_ml
    if "density_defaulted" not in assumptions:
        assumptions.append("density_defaulted")
    return 1.0


def _to_g(p: Product | None, qty: float, unit: str, assumptions: list) -> float:
    if unit == "g":
        return qty
    if unit == "ml":
        return qty * _density(p, assumptions)
    if unit == "piece":
        if p is None or p.piece_weight_g is None:
            raise RuleError("unit_not_convertible", "piece without piece_weight_g")
        return qty * p.piece_weight_g
    raise RuleError("invalid_argument", f"unknown unit {unit}")


def _from_g(p: Product, grams: float, unit: str, assumptions: list) -> float:
    if unit == "g":
        return grams
    if unit == "ml":
        return grams / _density(p, assumptions)
    if unit == "piece":
        if p.piece_weight_g is None:
            raise RuleError("unit_not_convertible", "piece without piece_weight_g")
        return grams / p.piece_weight_g
    raise RuleError("invalid_argument", f"unknown unit {unit}")


def _convert_unit(p: Product, qty: float, unit: str, target: str, assumptions: list) -> float:
    """Between g, ml and piece, through grams."""
    if unit == target:
        return qty
    return _from_g(p, _to_g(p, qty, unit, assumptions), target, assumptions)


def _yield(p: Product, assumptions: list) -> float:
    if p.yield_ratio is not None:
        return p.yield_ratio
    if "yield_defaulted" not in assumptions:
        assumptions.append("yield_defaulted")
    return 1.0


def _check_quantity(qty: float, unit: str, state: str | None) -> None:
    if not qty > 0:
        raise RuleError("invalid_argument", "quantity must be positive")
    if unit not in UNITS:
        raise RuleError("invalid_argument", f"unknown unit {unit}")
    if state is not None and state not in STATES:
        raise RuleError("invalid_argument", f"unknown state {state}")


def convert(
    p: Product, qty: float, unit: str, state: str | None = None, max_g: float = MAX_ITEM_G
) -> dict:
    """Everything the system derives from one logged quantity of a catalog product.

    basis_quantity: in the basis unit and basis state, the quantity nutrients scale by.
    mass_g: grams as measured, the weight that coverage is computed over.
    stock_quantity: in the product's unit and as sold, what leaves the pantry.
    """
    _check_quantity(qty, unit, state)
    assumptions: list = []
    state = state or p.basis_state  # an omitted state is the product's basis state (R1.16)
    if state != p.basis_state and "as_sold" not in (state, p.basis_state):
        raise RuleError("unit_not_convertible", f"no conversion {state} -> {p.basis_state}")
    n_qty, n_unit = _normalize(p, qty, unit)
    mass = _to_g(p, n_qty, n_unit, assumptions)
    if mass > max_g:
        raise RuleError("out_of_range", f"at most {max_g:g} g or ml")
    in_basis_unit = _convert_unit(p, n_qty, n_unit, p.basis_unit, assumptions)
    # yield_ratio converts as sold to the basis state; nothing else converts between states.
    if state == p.basis_state:
        basis_qty = in_basis_unit
        as_sold = in_basis_unit if state == "as_sold" else in_basis_unit / _yield(p, assumptions)
    else:  # measured as sold, basis in another state
        basis_qty, as_sold = in_basis_unit * _yield(p, assumptions), in_basis_unit
    stock = _convert_unit(p, as_sold, p.basis_unit, p.unit, assumptions)
    pieces = None
    if p.unit == "piece":
        pieces = stock
    elif p.piece_weight_g is not None:
        pieces = _to_g(p, stock, p.unit, assumptions) / p.piece_weight_g
    return {
        "basis_quantity": basis_qty,
        "mass_g": mass,
        "stock_quantity": stock,
        "stock_pieces": pieces,
        "assumptions": assumptions,
    }


def convert_measured_pieces(
    p: Product, qty: float, unit: str, state: str | None, pieces: float
) -> dict:
    """Whole pieces eaten and their weight measured (R2.18): nutrients and mass come from the
    weight, the stock that leaves is the pieces. Only for a product counted in pieces, so the
    pantry keeps whole pieces instead of the weight over an average piece."""
    if p.unit != "piece":
        raise RuleError("invalid_argument", "pieces go only with a product counted in pieces")
    if not pieces > 0:
        raise RuleError("invalid_argument", "pieces must be positive")
    if unit != "g":
        raise RuleError("invalid_argument", "pieces go with the measured weight in grams")
    out = convert(p, qty, unit, state)
    per_piece = out["mass_g"] / pieces
    low, high = (r * p.piece_weight_g for r in MEASURED_PIECE_RATIO)
    if not low <= per_piece <= high:
        raise RuleError("out_of_range", f"{per_piece:g} g a piece, outside {low:g}-{high:g}")
    return out | {"stock_quantity": pieces, "stock_pieces": pieces}


def free_mass_g(qty: float, unit: str, assumptions: list) -> float:
    """A free item has no product, so only grams and millilitres (at 1 g/ml) are meaningful."""
    _check_quantity(qty, unit, None)
    n_qty, n_unit = _normalize(None, qty, unit) if unit in HOUSEHOLD_ML else (qty, unit)
    if n_unit not in ("g", "ml"):
        raise RuleError(
            "invalid_argument", "a free item is measured in g, ml or a household measure"
        )
    mass = _to_g(None, n_qty, n_unit, assumptions)
    if mass > MAX_ITEM_G:
        raise RuleError("out_of_range", f"one item at most {MAX_ITEM_G} g or ml")
    return mass


# --- Day total (architecture section 3, "What a day's total is"; R1.1) --------------------------


@dataclass
class Entry:
    meal: str
    product: str | None
    quantity: float
    unit: str
    provenance: str
    state: str | None = None  # state the quantity was measured in; None = the product's basis_state
    free: dict = field(default_factory=dict)  # free_* values, only when product is None
    label: str = ""


def entry_values(e: Entry, assumptions: list | None = None) -> tuple[dict, float]:
    """Nutrients of one entry (None where unknown) and its mass in grams."""
    assumptions = [] if assumptions is None else assumptions
    if e.product is None:
        if e.provenance not in ESTIMATED:
            raise RuleError("invalid_argument", "a free item must carry an estimated provenance")
        if set(e.free) - set(CORE_NUTRIENTS):
            raise RuleError("invalid_argument", "a free item estimates the core nutrients only")
        return {n: e.free.get(n) for n in NUTRIENTS}, free_mass_g(e.quantity, e.unit, assumptions)
    p = CATALOG[e.product]
    c = convert(p, e.quantity, e.unit, e.state)
    assumptions.extend(a for a in c["assumptions"] if a not in assumptions)
    q = c["basis_quantity"]
    return {
        n: (p.values[n] * q / p.basis_quantity if n in p.values else None) for n in NUTRIENTS
    }, c["mass_g"]


def day_total(entries: list[Entry], target: dict) -> dict:
    """Totals with coverage, measured against estimated energy, and what remains (I1, I4).

    target: {kcal, protein_g, protein_g_max}. Values are unrounded; rounding is for display.
    """
    total = {n: 0.0 for n in NUTRIENTS}
    known = {n: False for n in NUTRIENTS}
    known_mass = {n: 0.0 for n in NUTRIENTS}
    split = {"measured": 0.0, "estimated": 0.0}
    all_mass = 0.0
    assumptions = []
    for i, e in enumerate(entries):
        entry_assumptions: list = []
        vals, m = entry_values(e, entry_assumptions)
        assumptions += [{"code": a, "entry": i} for a in entry_assumptions]
        all_mass += m
        for n in NUTRIENTS:
            if vals[n] is not None:
                total[n] += vals[n]
                known[n] = True
                known_mass[n] += m
        split["measured" if e.provenance in MEASURED else "estimated"] += vals["kcal"] or 0.0
    # An empty day has eaten nothing: 0, with coverage undefined. A logged day where no entry
    # knows a nutrient has an unknown total: NULL, never 0 (I4).
    totals = {}
    for n in NUTRIENTS:
        value = total[n] if (known[n] or not entries) else None
        coverage = 100 * known_mass[n] / all_mass if all_mass else None
        totals[n] = {"value": value, "coverage_pct": coverage}
    kcal, protein = totals["kcal"]["value"], totals["protein_g"]["value"]
    return {
        "totals": totals,
        "energy_split": split,
        "remaining": {
            "kcal": None if kcal is None else target["kcal"] - kcal,
            "protein_g": None if protein is None else target["protein_g"] - protein,
            "protein_g_to_max": None if protein is None else target["protein_g_max"] - protein,
        },
        "assumptions": assumptions,
    }


# --- The meal solver of propose_plan (requirements section 2.3, R1.2, R2.8) ---------------------

SOLVE_STEP = {"g": 1, "ml": 1, "piece": 1}  # whole grams, millilitres and pieces (R2.8)


def per_unit(product: str, unit: str) -> dict:
    """Nutrients of one unit of a product (one gram, millilitre or piece); None where unknown."""
    vals, _ = entry_values(Entry("", product, 1, unit, "weighed"))
    return vals


def _solve_linear(m: list[list[float]], b: list[float]) -> list[float] | None:
    """Gaussian elimination with partial pivoting; None when the system is singular."""
    n = len(b)
    a = [row[:] + [b[i]] for i, row in enumerate(m)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(a[r][col]))
        if abs(a[pivot][col]) < 1e-12:
            return None
        a[col], a[pivot] = a[pivot], a[col]
        for r in range(n):
            if r != col:
                f = a[r][col] / a[col][col]
                a[r] = [x - f * y for x, y in zip(a[r], a[col], strict=True)]
    return [a[i][n] / a[i][i] for i in range(n)]


def _least_change(
    a: list[list[float]], q0: list[float], e: list[float], r: list[float]
) -> list[float] | None:
    """The q with A q = r that changes the plan least: minimise sum(e_j * ((q_j - q0_j) / q0_j)^2).

    e_j is item j's planned energy, so a large item costs more to move, and with energy as the
    only goal every item moves by the same factor: the meal is scaled. With W = diag(e / q0^2):
    q = q0 + W^-1 A^T (A W^-1 A^T)^-1 (r - A q0). With as many items as goals the result is
    the exact solution of A q = r, whatever the weights.
    """
    k, n = len(a), len(q0)
    winv = [q0[j] * q0[j] / e[j] for j in range(n)]
    m = [[sum(a[i][j] * winv[j] * a[c][j] for j in range(n)) for c in range(k)] for i in range(k)]
    d = [r[i] - sum(a[i][j] * q0[j] for j in range(n)) for i in range(k)]
    y = _solve_linear(m, d)
    if y is None:
        return None
    return [q0[j] + winv[j] * sum(a[i][j] * y[i] for i in range(k)) for j in range(n)]


def solve_meal(fixed: list[Entry], solve: list[Entry], goal: dict, bounds: dict) -> dict:
    """Quantities of the `solve` items so the meal meets `goal` (meal totals per nutrient).

    `solve` entries carry the planned quantity and the unit to solve in; `bounds` maps a product
    to {min?, max?} in that unit. A quantity outside [max(0, min), max] is fixed at the bound it
    crossed and the rest are solved again (an active set). Rounding is half up to the unit's
    step; the residual is the goal minus the rounded meal, per goal nutrient.
    """
    goals = list(goal)
    if len(solve) < len(goals):
        return {"no_solution": "fewer_items_than_goals"}
    fixed_vals = {n: 0.0 for n in goals}
    for e in fixed:
        vals, _ = entry_values(e)
        for n in goals:
            if vals[n] is None:
                return {"no_solution": "unknown_value"}
            fixed_vals[n] += vals[n]
    a_full = []
    for e in solve:
        vals = per_unit(e.product, e.unit)
        if any(vals[n] is None for n in goals):
            return {"no_solution": "unknown_value"}
        a_full.append([vals[n] for n in goals])
    # Weights: each item's planned energy; equal weights if any is unknown or not positive.
    energy = [(per_unit(e.product, e.unit)["kcal"] or 0.0) * e.quantity for e in solve]
    weight = energy if all(x > 0 for x in energy) else [1.0] * len(solve)
    lo = [max(0.0, bounds.get(e.product, {}).get("min", 0.0)) for e in solve]
    hi = [bounds.get(e.product, {}).get("max", math.inf) for e in solve]
    at_bound: dict[int, float] = {}  # item index -> the bound it was fixed at
    by_user = False  # whether a bound the user gave (not non-negativity) was ever hit
    while True:
        free = [j for j in range(len(solve)) if j not in at_bound]
        if len(free) < len(goals):
            return {"no_solution": "bound_in_the_way" if by_user else "no_non_negative_solution"}
        r = [
            goal[n] - fixed_vals[n] - sum(a_full[j][i] * v for j, v in at_bound.items())
            for i, n in enumerate(goals)
        ]
        a = [[a_full[j][i] for j in free] for i in range(len(goals))]
        q = _least_change(a, [solve[j].quantity for j in free], [weight[j] for j in free], r)
        if q is None:
            return {"no_solution": "dependent_goals"}
        # The item furthest outside its range, relative to its planned quantity, goes to its bound.
        worst, worst_gap = None, 0.0
        for idx, j in enumerate(free):
            gap = max(lo[j] - q[idx], q[idx] - hi[j], 0.0) / solve[j].quantity
            if gap > worst_gap:
                worst, worst_gap = idx, gap
        if worst is None:
            break
        j = free[worst]
        below = q[worst] < lo[j]
        at_bound[j] = lo[j] if below else hi[j]
        by_user = by_user or not below or lo[j] > 0
    exact = (
        dict(zip([j for j in range(len(solve)) if j not in at_bound], q, strict=True)) | at_bound
    )
    items = []
    meal = dict(fixed_vals)
    for j, e in enumerate(solve):
        step = SOLVE_STEP[e.unit]
        rounded = round_half_up(exact[j], step)
        # Rounding never leaves the range: step back inside a bound it crossed.
        if rounded < lo[j]:
            rounded = math.ceil(lo[j] / step) * step
        if rounded > hi[j]:
            rounded = math.floor(hi[j] / step) * step
        for i, n in enumerate(goals):
            meal[n] += a_full[j][i] * rounded
        items.append({"product": e.product, "unit": e.unit, "exact": exact[j], "rounded": rounded})
    return {"items": items, "residual": {n: goal[n] - meal[n] for n in goals}}


# --- Cutting the plan after eating more (requirements R9.20) -----------------------------------

CUT_STEP = {"g": 5.0, "ml": 5.0, "piece": 1.0}
MIN_SAVING_KCAL = 25.0


def cut_plan(excess_kcal: float, meals: list[list[dict]], excess_protein_g: float = 0.0) -> dict:
    """What the meals still to be weighed go down to, so the day ends at its target.

    `meals` is in the order they are eaten. A line is {product, unit, quantity, planned, optional}:
    the quantity as it stands and the one first planned, which differ once it has been cut. An
    optional line, a snack or a treat, gives before any other and may leave the plan whole: going
    under half of what was first planned, it goes to 0. No other line goes under that half.

    Protein over its ceiling goes first, from the lines with the most protein per kcal, and what
    that saves counts for the energy. Then the energy: the last meal gives first and, in a meal,
    the line with the least protein per kcal, so the protein is the last thing to go. A line that
    would save less than MIN_SAVING_KCAL at its least is left alone, as is one without known values
    or in a unit nobody weighs. Quantities land on whole steps, on the side that eats less.
    """
    givers = []
    for m, meal in enumerate(meals):
        for n, line in enumerate(meal):
            if line["unit"] not in CUT_STEP:
                continue
            values = per_unit(line["product"], line["unit"])
            kcal, protein = values["kcal"], values["protein_g"]
            if kcal is None or protein is None or kcal <= 0:
                continue
            step = CUT_STEP[line["unit"]]
            half = math.ceil(line["planned"] / 2 / step - 1e-9) * step
            givers.append(
                {"at": (m, n), "kcal": kcal, "protein": protein, "step": step, "half": half,
                 "now": line["quantity"], "optional": line.get("optional", False)}
            )  # fmt: skip
    left = {"kcal": excess_kcal, "protein": excess_protein_g}
    cuts: dict[tuple[int, int], float] = {}

    def give(g: dict, nutrient: str) -> None:
        least = 0.0 if g["optional"] else g["half"]
        if left[nutrient] <= 1e-9 or (g["now"] - least) * g["kcal"] < MIN_SAVING_KCAL:
            return
        to = math.floor((g["now"] - left[nutrient] / g[nutrient]) / g["step"] + 1e-9) * g["step"]
        if to < g["half"]:
            to = least
        for n in left:
            left[n] -= (g["now"] - to) * g[n]
        g["now"] = cuts[g["at"]] = to

    for g in sorted(givers, key=lambda g: (not g["optional"], -g["protein"] / g["kcal"], g["at"])):
        if g["protein"] > 0:
            give(g, "protein")
    for g in sorted(
        givers,
        key=lambda g: (not g["optional"], -g["at"][0], g["protein"] / g["kcal"], g["at"][1]),
    ):
        give(g, "kcal")
    return {
        "cuts": [{"meal": m, "line": n, "quantity": to} for (m, n), to in cuts.items()],
        "left_kcal": max(left["kcal"], 0.0),
        "left_protein_g": max(left["protein"], 0.0),
    }


# --- Stock from movements (requirements section 2.6, R1.3-R1.5, I7) ---------------------------


def stock_view(p: Product, on_hand: float) -> dict:
    """Stock in the product's unit, as sold, and in pieces and packages where defined (R1.15)."""
    pieces = None
    if p.unit == "piece":
        pieces = on_hand
    elif p.piece_weight_g is not None:
        grams = on_hand if p.unit == "g" else on_hand * (p.density_g_per_ml or 1.0)
        pieces = grams / p.piece_weight_g
    packages = on_hand / p.package_quantity if p.package_quantity else None
    return {"stock": on_hand, "pieces": pieces, "packages": packages}


def _as_stock(p: Product, q: dict) -> float:
    """A pantry quantity: as sold unless stated, since a purchase or a stock-out is what the
    package says, not the basis state an intake defaults to (R1.16 is about eating)."""
    state = q.get("state") or "as_sold"
    return convert(p, q["value"], q["unit"], state, MAX_MOVEMENT_G)["stock_quantity"]


def _piece_in_stock_units(p: Product) -> float | None:
    if p.unit == "piece":
        return 1.0
    if p.piece_weight_g is None:
        return None
    return p.piece_weight_g if p.unit == "g" else p.piece_weight_g / (p.density_g_per_ml or 1.0)


def stock_move(product: str, on_hand: float, op: dict) -> dict:
    """One inventory write: the movement it records and the stock it leaves (I7, R1.4).

    op is {kind: purchase, quantity, stated_total?}, {kind: recount, counted} or
    {kind: stock_out, quantity | all: true, reason}, or {kind: eaten, taken}, where taken is
    already in the product's unit. What is eaten a little over the computed stock, by at most 10%
    of it, only says that the package held more than it printed: it leaves zero, not less
    (R9.48). Quantities are {value, unit, state?}; stock
    is in the product's unit, as sold. Warnings: a recount difference over 1 piece (counted in
    pieces) or over 10% of the computed stock (R1.5); a stated total off by more than half a
    piece (stated in pieces) or 10% of itself (R3.15).
    """
    p = CATALOG[product]
    kind = op["kind"]
    warnings = []
    if kind == "purchase":
        movement = _as_stock(p, op["quantity"])
    elif kind == "recount":
        counted = op["counted"]
        if counted["value"] < 0:
            raise RuleError("invalid_argument", "a count cannot be negative")
        # Zero is a real count, "none left" (R1.5, 2026-11-21): no conversion is needed for it.
        found = 0.0 if counted["value"] == 0 else _as_stock(p, counted | {"state": "as_sold"})
        movement = found - on_hand
        piece = _piece_in_stock_units(p)
        if (counted["unit"] == "piece" or p.unit == "piece") and piece is not None:
            threshold = piece
        else:
            threshold = RECOUNT_SHARE * abs(on_hand)
        if abs(movement) > threshold + 1e-9:
            warnings.append("recount_difference")
    elif kind == "stock_out":
        if op["reason"] not in ("waste", "other_use"):
            raise RuleError("invalid_argument", "a stock-out is waste or other_use")
        if op.get("all"):
            if on_hand <= 0:
                raise RuleError("invalid_argument", "nothing on hand to take out")
            movement = -on_hand
        else:
            movement = -_as_stock(p, op["quantity"])
    elif kind == "eaten":
        movement = -op["taken"]
        if on_hand > 0 and 0 < -(on_hand + movement) <= SETTLED_SHARE * op["taken"] + 1e-9:
            movement = -on_hand
    else:
        raise RuleError("invalid_argument", f"unknown movement {kind!r}")
    after = on_hand + movement
    stated = op.get("stated_total")
    if kind == "purchase" and stated is not None:
        stated_stock = _as_stock(p, stated | {"state": "as_sold"})
        piece = _piece_in_stock_units(p)
        if stated["unit"] == "piece" and piece is not None:
            tolerance = STATED_PIECE_TOLERANCE * piece
        else:
            tolerance = RECOUNT_SHARE * abs(stated_stock)
        if abs(stated_stock - after) > tolerance + 1e-9:
            warnings.append("stated_total_mismatch")
    if after < 0:
        warnings.append("negative_stock")
    return {"movement": movement, **stock_view(p, after), "warnings": warnings}


def shopping_list(planned: list[dict], on_hand: dict) -> list[dict]:
    """What to buy for pending plan lines: planned minus stock per product, packages rounded up.

    planned: [{product, quantity}] for the range; on_hand: product -> stock. Products with
    enough stock are left out (R1.3). Negative stock counts as none.
    """
    needed: dict[str, float] = {}
    for line in planned:
        p = CATALOG[line["product"]]
        needed[line["product"]] = needed.get(line["product"], 0.0) + _as_stock(p, line["quantity"])
    out = []
    for key in sorted(needed):
        p = CATALOG[key]
        have = on_hand.get(key, 0.0)
        short = needed[key] - max(have, 0.0)
        if short <= 1e-9:
            continue
        packages = math.ceil(short / p.package_quantity - 1e-9) if p.package_quantity else None
        out.append(
            {"product": key, "planned": needed[key], "on_hand": have, "short": short,
             "packages_to_buy": packages}
        )  # fmt: skip
    return out


# --- Weight trend and expenditure (architecture section 5, rules 1-3) ---------------------------


def weight_trend(weights: list[float | None]) -> list[float | None]:
    """Exponential smoothing over consecutive days; a day without a weight carries the trend."""
    trend, out = None, []
    for w in weights:
        if w is not None:
            trend = w if trend is None else trend + TREND_SMOOTHING * (w - trend)
        out.append(trend)
    return out


def moving_average(values: list[float | None], window: int) -> list[dict]:
    """Per day, the mean of the values in the window ending that day, over the days that have
    one, with how many entered (R2.20). A day without a weigh-in does not break the mean."""
    _check_window(window)
    out = []
    for i in range(len(values)):
        seen = [x for x in values[max(0, i - window + 1) : i + 1] if x is not None]
        out.append({"mean": sum(seen) / len(seen) if seen else None, "n": len(seen)})
    return out


def window_change(values: list[float | None], window: int) -> dict:
    """The last window's mean against the window before it (R2.20). values are consecutive days
    ending on the last day of the current window. The rate is per 7 days, and null unless both
    windows hold RATE_MIN_WEIGH_INS values: two noisy weigh-ins make no rate."""
    _check_window(window)
    if len(values) < 2 * window:
        raise RuleError("invalid_argument", "two windows of days are needed")
    current = moving_average(values[-window:], window)[-1]
    previous = moving_average(values[-2 * window : -window], window)[-1]
    difference = None
    if current["mean"] is not None and previous["mean"] is not None:
        difference = current["mean"] - previous["mean"]
    rate = None
    if difference is not None and min(current["n"], previous["n"]) >= RATE_MIN_WEIGH_INS:
        rate = difference / window * 7
    return {"current": current, "previous": previous, "difference": difference, "per_week": rate}


def _check_window(window: int) -> None:
    low, high = AVERAGE_WINDOW_DAYS
    if not low <= window <= high:
        raise RuleError("invalid_argument", f"the window is {low}-{high} days")


MIN_LOSS_KG = 1.0  # under it, what the loss was made of is noise
PACE_BLOCK_DAYS = 28
PACE_BLOCKS = 4


def body_change(start: dict, end: dict) -> dict:
    """What a change of weight was made of, from two moving averages {weight_kg, fat_pct} (R9.23).

    Fat is the mean weight times the mean fat percentage; the rest is water, muscle and all else.
    Changes are end minus start. The share of fat is given only for a loss of MIN_LOSS_KG or more
    in which fat went down, and is at most 100: losing more fat than weight is all fat.
    """
    fat = [x["weight_kg"] * x["fat_pct"] / 100 for x in (start, end)]
    weight = end["weight_kg"] - start["weight_kg"]
    fat_change = fat[1] - fat[0]
    share = None
    if weight <= -MIN_LOSS_KG and fat_change < 0:
        share = min(100 * fat_change / weight, 100.0)
    return {
        "weight_kg": weight,
        "fat_kg": fat_change,
        "lean_kg": weight - fat_change,
        "fat_share_pct": share,
    }


MAX_PER_100 = {"kcal": 900.0, "protein_g": 100.0, "fat_g": 100.0, "carbs_g": 100.0}
ENERGY_TOLERANCE = 0.15


def label_check(basis_g: float, figures: dict[str, float | None]) -> dict:
    """What a typed or transcribed label cannot be (R9.27). basis_g is the mass its figures are on.
    over names the figures no food reaches per 100 g; energy_from_macros is 4, 4 and 9 kcal per
    gram, and mismatch says it is over 15% away from the energy printed. An unknown figure is
    never judged, and without all four there is no energy to compare."""
    over = [
        n
        for n, limit in MAX_PER_100.items()
        if figures[n] is not None and 100 * figures[n] / basis_g > limit
    ]
    kcal, p, f, c = (figures[n] for n in MAX_PER_100)
    if None in (kcal, p, f, c):
        return {"over": over, "energy_from_macros": None, "mismatch": False}
    energy = 4 * p + 9 * f + 4 * c
    return {
        "over": over,
        "energy_from_macros": energy,
        "mismatch": abs(kcal - energy) > ENERGY_TOLERANCE * max(kcal, energy),
    }


def weekly_pace(averages: list[float | None]) -> list[dict]:
    """The change per week in the last blocks of four weeks, the oldest first (R9.23). averages are
    the moving averages of consecutive days; blocks count back from the last day and share their
    ends. A block with no average at either end is left out."""
    out = []
    to = len(averages) - 1
    for _ in range(PACE_BLOCKS):
        since = to - PACE_BLOCK_DAYS
        if since < 0:
            break
        a, b = averages[since], averages[to]
        if a is not None and b is not None:
            out.append({"from": since, "to": to, "per_week": (b - a) / PACE_BLOCK_DAYS * 7})
        to = since
    return out[::-1]


def ols_slope(ys: list[float]) -> float:
    n = len(ys)
    x_mean, y_mean = (n - 1) / 2, sum(ys) / n
    num = sum((x - x_mean) * (y - y_mean) for x, y in enumerate(ys))
    den = sum((x - x_mean) ** 2 for x in range(n))
    return num / den


def mifflin_st_jeor(sex: str, weight_kg: float, height_cm: float, age_years: int) -> float:
    base = 10 * weight_kg + 6.25 * height_cm - 5 * age_years
    return base + (5 if sex == "male" else -161)


def age_on(birth: date, on: date) -> int:
    return on.year - birth.year - ((on.month, on.day) < (birth.month, birth.day))


def expenditure(days: list[dict], as_of: date, profile: dict) -> dict:
    """Energy expenditure from the 28 complete diet days before as_of, or the prior.

    days: consecutive ascending {day, weight_kg?, intake_kcal?, flags?} up to as_of - 1 at least.
    Intake is the day's total, or the legacy summary for imported days; None when not logged.
    """
    by_day = {d["day"]: d for d in days}
    first = min(by_day)
    span = (as_of - first).days
    series = [by_day.get(first + timedelta(i), {}) for i in range(span)]
    trend = weight_trend([d.get("weight_kg") for d in series])
    window = list(range(max(0, span - WINDOW_DAYS), span))
    window_from, window_to = first + timedelta(window[0]), first + timedelta(window[-1])
    latest_trend = next((t for t in reversed(trend) if t is not None), None)
    flagged = [(first + timedelta(i)).isoformat() for i in window if series[i].get("flags")]
    intakes = [series[i]["intake_kcal"] for i in window if series[i].get("intake_kcal") is not None]
    window_trend = [trend[i] for i in window]
    if len(window) == WINDOW_DAYS and None not in window_trend and intakes:
        slope = ols_slope(window_trend)
        mean_intake = sum(intakes) / len(intakes)
        # Losing weight is a negative slope: the deficit adds to what was eaten.
        value = mean_intake - slope * ENERGY_DENSITY_KCAL_PER_KG
        return {
            "method": "adaptive",
            "kcal": value,
            "window_from": window_from.isoformat(),
            "window_to": window_to.isoformat(),
            "mean_intake_kcal": mean_intake,
            "intake_days": len(intakes),
            "trend_slope_kg_per_day": slope,
            "trend_weight_kg": latest_trend,
            "energy_density_kcal_per_kg": ENERGY_DENSITY_KCAL_PER_KG,
            "flagged_days": flagged,
        }
    if latest_trend is None:
        raise RuleError("invalid_argument", "the prior needs at least one weigh-in")
    age = age_on(profile["birth_date"], as_of)
    rmr = mifflin_st_jeor(profile["sex"], latest_trend, profile["height_cm"], age)
    return {
        "method": "prior",
        "kcal": rmr * profile["activity_factor"],
        "rmr_kcal": rmr,
        "age_years": age,
        "trend_weight_kg": latest_trend,
        "activity_factor": profile["activity_factor"],
        "flagged_days": flagged,
    }


# --- Targets (architecture section 5, rules 4-6; I10) -------------------------------------------


def propose_targets(
    expenditure_kcal: float,
    trend_weight_kg: float,
    settings: dict,
    as_of: date,
    previous: dict | None,
) -> dict:
    """A target set per day type, or not_due under the cadence rule.

    settings: rate_pct_per_week, protein_g_per_kg, protein_g_max, offsets {type: kcal},
    weekly_pattern {type: days, summing to 7}. previous: the set in force, {effective_from,
    weekly_pattern, kcal {type: kcal}, protein_g, trend_weight_kg}, or None.
    """
    pattern, offsets = settings["weekly_pattern"], settings["offsets"]
    _check_pattern(pattern, offsets)
    if previous is not None:
        due = date.fromisoformat(previous["effective_from"]) + timedelta(CADENCE_DAYS)
        if as_of < due:
            return {"status": "not_due", "next_due": due.isoformat()}
    adjustments = []
    rate = min(max(settings["rate_pct_per_week"], RATE_PCT_MIN), RATE_PCT_MAX)
    if rate != settings["rate_pct_per_week"]:
        adjustments.append("rate_clamped")
    deficit = rate / 100 * trend_weight_kg * ENERGY_DENSITY_KCAL_PER_KG / 7
    weekly = expenditure_kcal - deficit
    if previous is not None:
        prev_weekly = weekly_average(previous["kcal"], previous["weekly_pattern"])
        capped = min(max(weekly, prev_weekly - MAX_CHANGE_KCAL), prev_weekly + MAX_CHANGE_KCAL)
        if capped != weekly:
            adjustments.append("change_capped")
            weekly = capped
    base = weekly - sum(pattern[t] * offsets[t] for t in pattern) / 7
    per_kg = min(max(settings["protein_g_per_kg"], PROTEIN_G_PER_KG_MIN), PROTEIN_G_PER_KG_MAX)
    if per_kg != settings["protein_g_per_kg"]:
        adjustments.append("protein_clamped")
    protein = round_half_up(per_kg * trend_weight_kg)
    targets = _spread(base, protein, trend_weight_kg, settings, adjustments)
    return {
        "status": "proposed",
        "effective_from": as_of.isoformat(),
        "deficit_kcal": deficit,
        "weekly_kcal_unrounded": weekly,
        "weekly_kcal": weekly_average({t: x["kcal"] for t, x in targets.items()}, pattern),
        "rate_pct_per_week": rate,
        "weekly_pattern": pattern,
        "targets": targets,
        "adjustments": adjustments,
    }


def respread_targets(previous: dict, settings: dict, as_of: date) -> dict:
    """A new weekly pattern re-spreads the weekly average of the set in force (R3.11).

    The routine changed, not the energy balance, so the weekly average is kept, the cadence does
    not apply and protein stays. A week that merely turns out different from the pattern is not a
    respread: each day takes its type's target, and the week's total follows from the days.
    """
    pattern, offsets = settings["weekly_pattern"], settings["offsets"]
    _check_pattern(pattern, offsets)
    if pattern == previous["weekly_pattern"]:
        raise RuleError("invalid_argument", "the weekly pattern did not change")
    weekly = weekly_average(previous["kcal"], previous["weekly_pattern"])
    base = weekly - sum(pattern[t] * offsets[t] for t in pattern) / 7
    adjustments = ["respread"]
    targets = _spread(
        base, previous["protein_g"], previous["trend_weight_kg"], settings, adjustments
    )
    return {
        "status": "proposed",
        "effective_from": as_of.isoformat(),
        "weekly_kcal_unrounded": weekly,
        "weekly_kcal": weekly_average({t: x["kcal"] for t, x in targets.items()}, pattern),
        "weekly_pattern": pattern,
        "targets": targets,
        "adjustments": adjustments,
    }


def weekly_average(kcal: dict, pattern: dict) -> float:
    return sum(pattern[t] * kcal[t] for t in pattern) / 7


def _check_pattern(pattern: dict, offsets: dict) -> None:
    if sum(pattern.values()) != 7 or set(pattern) - set(offsets):
        raise RuleError("invalid_argument", "weekly_pattern must cover 7 days of known day types")


def protein_bound(kcal: float, trend_weight_kg: float) -> int:
    """The sane upper bound of a day type's protein (R5.23): 2.5 g/kg and 35% of energy, rounded down."""
    return math.floor(
        min(
            PROTEIN_MAX_G_PER_KG * trend_weight_kg,
            PROTEIN_MAX_ENERGY_SHARE * kcal / KCAL_PER_G_PROTEIN,
        )
    )


def _spread(
    base: float, protein: float, trend_weight_kg: float, settings: dict, adjustments: list
) -> dict:
    """Per day type: base plus offset, rounded, floored; protein bounded, and the fat floor."""
    if settings["protein_g_max"] < protein:
        raise RuleError("out_of_range", "the protein ceiling is below the protein target")
    targets = {}
    for t, offset in settings["offsets"].items():
        kcal = round_half_up(base + offset, KCAL_STEP)
        if kcal < KCAL_FLOOR:
            kcal = KCAL_FLOOR
            if "floor_applied" not in adjustments:
                adjustments.append("floor_applied")
        bound = protein_bound(kcal, trend_weight_kg)
        protein_max = min(settings["protein_g_max"], bound)
        if protein_max < settings["protein_g_max"] and "protein_max_bounded" not in adjustments:
            adjustments.append("protein_max_bounded")
        protein_t = min(protein, protein_max)
        if protein_t < protein and "protein_bounded" not in adjustments:
            adjustments.append("protein_bounded")
        targets[t] = {
            "kcal": kcal,
            "protein_g": protein_t,
            "protein_g_max": protein_max,
            "fat_g_min": round_half_up(FAT_FLOOR_SHARE * kcal / KCAL_PER_G_FAT),
        }
    return targets


# --- Scenarios of docs/03-requirements.md, section 1 --------------------------------------------

# Targets: rest 2,000 kcal; strength and cardio use the default offsets (architecture section 6).
TARGETS = {
    "rest": {"kcal": 2000, "protein_g": 170, "protein_g_max": 200},
    "strength": {"kcal": 2450, "protein_g": 170, "protein_g_max": 200},
    "cardio": {"kcal": 2350, "protein_g": 170, "protein_g_max": 200},
}

# S1 — rest day at home (modelled on 2026-11-16)
S1_PLANNED_BREAKFAST = [
    Entry("breakfast", "egg", 240, "g", "weighed"),
    Entry("breakfast", "boneless", 100, "g", "weighed"),
    Entry("breakfast", "linseed_bread", 70, "g", "weighed"),
]
S1_CANDIDATE_BREAKFAST = [
    Entry("breakfast", "egg", 240, "g", "weighed"),
    Entry("breakfast", "boneless", 110, "g", "weighed"),
]
S1 = [
    Entry("breakfast", "egg", 242, "g", "weighed"),
    Entry("breakfast", "boneless", 106, "g", "weighed"),
    Entry("lunch", "burger", 238, "g", "weighed"),
    Entry("lunch", "monterey", 31, "g", "weighed"),
    Entry("lunch", "bun", 125, "g", "weighed"),
    Entry("dinner", "shake", 1, "piece", "label_portion"),
]

# S2 — shopping day (modelled on 2026-11-10)
S2 = [
    Entry("breakfast", "egg", 237, "g", "weighed"),
    Entry("breakfast", "bacon", 97, "g", "weighed"),
    Entry("breakfast", "linseed_bread", 50, "g", "weighed"),
    Entry("breakfast", "milk", 1, "package", "label_portion"),
    Entry("lunch", "tuna", 201, "g", "weighed"),
    Entry("lunch", "monterey", 32, "g", "weighed"),
    Entry("lunch", "donut", 1, "piece", "label_portion"),
    Entry("snack", "gum", 4.5, "g", "weighed"),
    Entry("snack", "melon", 20, "g", "estimated_description", label="Cantaloupe, 2 cubes"),
    Entry("snack", "melon", 20, "g", "estimated_description", label="Cantaloupe, 2 more cubes"),
    Entry(
        "snack",
        None,
        10,
        "g",
        "estimated_description",
        free={"kcal": 35},
        label="Lemon pie, a teaspoon",
    ),
    Entry("dinner", "yogurt", 252, "g", "weighed"),
    Entry("dinner", "shake", 1, "piece", "label_portion"),
]

# S3 — eating out (modelled on 2026-11-13)
S3_MENU_OPTIONS = {
    "Philly cheesesteak": {"kcal": 900, "protein_g": 45, "fat_g": 45, "carbs_g": 75},
    "Spicy crispy chicken sandwich": {"kcal": 750, "protein_g": 35, "fat_g": 35, "carbs_g": 70},
}
S3_BEFORE_RESTAURANT = [
    Entry("breakfast", "egg", 232, "g", "weighed"),
    Entry("breakfast", "nuggets", 100, "g", "weighed"),
    Entry("breakfast", "monterey", 29, "g", "weighed"),
    Entry("breakfast", "milk", 1, "package", "label_portion"),
    Entry("snack", "jerky_snack", 5, "g", "estimated_photo"),
    Entry("snack", "jerky_snack", 20, "g", "estimated_photo"),
]
S3 = S3_BEFORE_RESTAURANT + [
    Entry(
        "lunch",
        None,
        300,
        "g",
        "estimated_photo",
        free=S3_MENU_OPTIONS["Spicy crispy chicken sandwich"],
        label="Spicy crispy chicken sandwich",
    ),
    Entry("lunch", "dark_lager", 1000, "ml", "label_portion"),
    Entry(
        "lunch",
        None,
        200,
        "g",
        "estimated_photo",
        free={"kcal": 350, "protein_g": 12, "fat_g": 25, "carbs_g": 18},
        label="Cheese-stuffed battered chile",
    ),
    Entry("dinner", "shake", 1, "piece", "label_portion"),
]

# S4 — cooking at home (modelled on 2026-10-31)
S4 = [
    Entry("breakfast", "egg", 238, "g", "weighed"),
    Entry("breakfast", "bacon", 52, "g", "weighed"),
    Entry("breakfast", "surimi", 40, "g", "weighed"),
    Entry("breakfast", "linseed_bread", 80, "g", "weighed"),
    Entry("lunch", "ribeye", 212, "g", "weighed"),
    Entry("lunch", "shrimp", 225, "g", "weighed"),  # no state given: the product's basis, thawed
    Entry("lunch", "linseed_bread", 76, "g", "weighed"),
    Entry(
        "lunch",
        "salsa_macha",
        1,
        "tbsp",
        "estimated_description",
        label="Salsa macha, 1 tablespoon",
    ),
    Entry("dinner", "shake", 1, "piece", "label_portion"),
]

# S5 — night out across midnight (modelled on 2026-11-14 and 15)
S5 = [
    Entry("breakfast", "tuna", 200, "g", "weighed"),
    Entry("breakfast", "monterey", 19, "g", "weighed"),
    Entry("breakfast", "milk", 1, "package", "label_portion"),
    Entry("breakfast", "linseed_bread", 71, "g", "weighed"),
    Entry("snack", "monterey", 10, "g", "weighed", label="Monterey, eaten right after buying"),
    Entry(
        "lunch",
        None,
        450,
        "g",
        "estimated_photo",
        free={"kcal": 1100, "protein_g": 40, "fat_g": 45, "carbs_g": 130},
        label="Half a hot honey pizza",
    ),
    Entry(
        "lunch",
        None,
        250,
        "ml",
        "estimated_photo",
        free={"kcal": 180, "protein_g": 0, "fat_g": 0, "carbs_g": 22},
        label="Sangria, one glass",
    ),
    Entry("dinner", "lager", 710, "ml", "label_portion", label="Lager, 2 x 355 ml"),
    Entry(
        "dinner",
        None,
        2000,
        "ml",
        "estimated_description",
        free={"kcal": 640, "protein_g": 0, "fat_g": 0, "carbs_g": 60},
        label="Paloma, first estimate 2 L",
    ),
    Entry("dinner", "shake", 1, "piece", "label_portion"),
]
# The user corrects the paloma: mostly ice, one small bottle of soda (correct_entry supersedes it, I8).
S5_PALOMA_CORRECTED = Entry(
    "dinner",
    None,
    600,
    "ml",
    "estimated_description",
    free={"kcal": 260, "protein_g": 0, "fat_g": 0, "carbs_g": 30},
    label="Paloma, corrected",
)
S5_CORRECTED = [e for e in S5 if not e.label.startswith("Paloma")] + [S5_PALOMA_CORRECTED]

SCENARIO_DAYS = {
    "s1_day": (S1, "rest"),
    "s2_day": (S2, "strength"),
    "s3_before_restaurant": (S3_BEFORE_RESTAURANT, "strength"),
    "s3_day": (S3, "strength"),
    "s4_day": (S4, "strength"),
    "s5_day_before_correction": (S5, "rest"),
    "s5_day_after_correction": (S5_CORRECTED, "rest"),
}


# --- Printed summary for the requirements ---------------------------------------------------------


def solve_two(a: str, b: str, kcal: float, protein: float) -> tuple[float, float]:
    """Grams of products a and b whose energy and protein meet the goal (2 x 2 linear system)."""
    pa, pb = CATALOG[a].values, CATALOG[b].values
    det = pa["kcal"] * pb["protein_g"] - pb["kcal"] * pa["protein_g"]
    qa = (kcal * pb["protein_g"] - pb["kcal"] * protein) / det * 100
    qb = (pa["kcal"] * protein - kcal * pa["protein_g"]) / det * 100
    return qa, qb


def show(title: str, entries: list[Entry], day_type: str) -> None:
    print(f"\n## {title} ({day_type})")
    for e in entries:
        vals, _ = entry_values(e)
        name = e.label or (CATALOG[e.product].name if e.product else "free item")
        print(
            f"  {e.meal:9} {name:38} {e.quantity:>7g} {e.unit:5} {e.provenance:22} "
            + " ".join(
                f"{n}={vals[n]:.1f}" if vals[n] is not None else f"{n}=NULL" for n in NUTRIENTS
            )
        )
    r = day_total(entries, TARGETS[day_type])

    def r1(x):
        return None if x is None else round(x, 1)

    print("  total:", {n: r1(t["value"]) for n, t in r["totals"].items()})
    print("  coverage_pct:", {n: r1(t["coverage_pct"]) for n, t in r["totals"].items()})
    print("  kcal_measured_vs_estimated:", {k: round(x) for k, x in r["energy_split"].items()})
    print("  remaining:", {k: round(x, 1) for k, x in r["remaining"].items()})
    if r["assumptions"]:
        print("  assumptions:", r["assumptions"])


if __name__ == "__main__":
    show("S1 planned breakfast", S1_PLANNED_BREAKFAST, "rest")
    goal = {
        n: t["value"] for n, t in day_total(S1_PLANNED_BREAKFAST, TARGETS["rest"])["totals"].items()
    }
    egg_g, boneless_g = solve_two("egg", "boneless", goal["kcal"], goal["protein_g"])
    print(f"  solve without bread: egg {egg_g:.1f} g, boneless {boneless_g:.1f} g (exact)")
    pieces = round_half_up(egg_g / CATALOG["egg"].piece_weight_g)
    rounded = [
        Entry("breakfast", "egg", pieces, "piece", "weighed"),
        Entry("breakfast", "boneless", round_half_up(boneless_g, 5), "g", "weighed"),
    ]
    show(f"S1 solved breakfast, rounded ({pieces} eggs)", rounded, "rest")
    # The same request with the eggs fixed at 4 and only energy as the goal.
    fixed_egg, _ = entry_values(Entry("breakfast", "egg", 4, "piece", "weighed"))
    only_b = (goal["kcal"] - fixed_egg["kcal"]) / CATALOG["boneless"].values["kcal"] * 100
    show(
        f"S1 solved breakfast, 4 eggs fixed, energy only (boneless exact {only_b:.1f} g)",
        [
            Entry("breakfast", "egg", 4, "piece", "weighed"),
            Entry("breakfast", "boneless", round_half_up(only_b, 5), "g", "weighed"),
        ],
        "rest",
    )
    show("S1 candidate breakfast without bread", S1_CANDIDATE_BREAKFAST, "rest")
    show("S1 day", S1, "rest")
    egg = CATALOG["egg"]
    egg_out = convert(egg, 242, "g")["stock_quantity"] + convert(egg, 2, "piece")["stock_quantity"]
    print(f"  egg stock change: -{egg_out:g} g = -{egg_out / egg.piece_weight_g:.2f} pieces")

    show("S2 day", S2, "strength")
    print(
        "  bun recount: opening 4 pcs, purchase 8 pcs, counted 13 pcs -> adjustment",
        f"{(13 - (4 + 8)) * CATALOG['bun'].piece_weight_g:+g} g",
    )
    print("  shopping list (next 3 days):")
    for row in shopping_list(
        [
            {"product": k, "quantity": {"value": g, "unit": "g"}}
            for k, g in {"egg": 720, "linseed_bread": 210, "monterey": 90, "bun": 372}.items()
        ],
        {"egg": 300, "linseed_bread": 400, "monterey": 60, "bun": 13 * 62},
    ):
        print("   ", row)

    before = day_total(S3_BEFORE_RESTAURANT, TARGETS["strength"])
    show("S3 before the restaurant", S3_BEFORE_RESTAURANT, "strength")
    for name, vals in S3_MENU_OPTIONS.items():
        print(
            f"  option {name}: remaining after = {round(before['remaining']['kcal'] - vals['kcal'])} kcal, "
            f"{round(before['remaining']['protein_g'] - vals['protein_g'], 1)} g protein"
        )
    show("S3 day", S3, "strength")

    show("S4 day", S4, "strength")
    print(
        f"  shrimp stock change: -{convert(CATALOG['shrimp'], 225, 'g')['stock_quantity']:.1f} g as sold"
        " for 225 g thawed"
    )

    show("S5 day, before the correction", S5, "rest")
    show("S5 day, after the correction", S5_CORRECTED, "rest")
