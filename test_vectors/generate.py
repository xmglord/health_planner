"""Write the shared test vectors (docs/03-requirements.md, section 3) from reference.py.

    python3 test_vectors/generate.py           # rewrite the JSON files
    python3 test_vectors/generate.py --check   # exit 1 if a committed file differs

Expected values come from the reference implementation, never from a hand or a model. Cases
marked with a `derivation` are also worked out by hand in that text, and this script asserts that
the reference agrees, so the vectors do not merely restate the reference.
"""

import json
import math
import sys
from dataclasses import asdict
from datetime import date, datetime, time, timedelta
from pathlib import Path

import generate_training
import reference as ref
from vector_format import FORMAT_VERSION, case, close, run, suite

HERE = Path(__file__).parent


# --- catalog.json ---------------------------------------------------------------------------------


def catalog() -> dict:
    products = {}
    for key, p in ref.CATALOG.items():
        d = asdict(p)
        d["nutrients"] = {n: d["values"].get(n) for n in ref.NUTRIENTS}
        del d["values"]
        products[key] = d
    return {
        "format_version": FORMAT_VERSION,
        "description": "Synthetic catalog shared by every suite. Values are invented; nutrients are per basis, "
        "null where unknown.",
        "products": products,
    }


# --- unit_conversion.json -------------------------------------------------------------------------


def quantity(value, unit, state=None) -> dict:
    return {"value": value, "unit": unit, "state": state}


def conversion_case(cid, description, product, q, derivation=None, expect=None):
    out = run(ref.convert, ref.CATALOG[product], q["value"], q["unit"], q["state"])
    if expect is not None:
        for k, x in expect.items():
            assert (out[k] == x) if isinstance(x, (str, list)) or x is None else close(out[k], x), (
                cid,
                k,
                out[k],
                x,
            )
    return case(cid, description, {"product": product, "quantity": q}, out, derivation)


def unit_conversion() -> dict:
    cases = [
        conversion_case(
            "grams_basis_grams",
            "Grams of a product with a 100 g basis",
            "egg",
            quantity(242, "g"),
            "242 g on a 100 g basis: basis 242, mass 242, stock 242 g = 242/60 pieces",
            {"basis_quantity": 242, "mass_g": 242, "stock_quantity": 242, "stock_pieces": 242 / 60},
        ),
        conversion_case(
            "pieces_to_grams",
            "Pieces through piece_weight_g (S1 step 4)",
            "egg",
            quantity(2, "piece"),
            "2 x 60 g = 120 g",
            {"basis_quantity": 120, "stock_quantity": 120, "stock_pieces": 2},
        ),
        conversion_case(
            "piece_basis_piece",
            "A product kept and based in pieces",
            "shake",
            quantity(1, "piece"),
            "1 piece, mass 330 g",
            {"basis_quantity": 1, "mass_g": 330, "stock_pieces": 1},
        ),
        conversion_case(
            "grams_to_piece_basis",
            "Grams of a product based in pieces",
            "shake",
            quantity(165, "g"),
            "165 / 330 = 0.5 piece",
            {"basis_quantity": 0.5, "stock_quantity": 0.5},
        ),
        conversion_case(
            "package_ml_with_density",
            "One package of a liquid (S2 step 1)",
            "milk",
            quantity(1, "package"),
            "1 x 1000 ml; mass 1000 x 1.03 = 1030 g",
            {"basis_quantity": 1000, "mass_g": 1030, "stock_quantity": 1000},
        ),
        conversion_case(
            "half_package",
            "Half a bag through package_quantity (S5 step 6)",
            "popcorn",
            quantity(0.5, "package"),
            "0.5 x 80 g = 40 g",
            {"basis_quantity": 40},
        ),
        conversion_case(
            "tablespoon_with_density",
            "A household measure (S4 step 4)",
            "salsa_macha",
            quantity(1, "tbsp"),
            "15 ml x 0.92 g/ml = 13.8 g",
            {"basis_quantity": 13.8, "mass_g": 13.8},
        ),
        conversion_case(
            "cup_without_density",
            "A household measure of a product in grams with no density",
            "yogurt",
            quantity(1, "cup"),
            "240 ml at the default 1 g/ml = 240 g",
            {"basis_quantity": 240, "assumptions": ["density_defaulted"]},
        ),
        conversion_case(
            "ml_basis_ml",
            "Millilitres of a liquid based in millilitres",
            "lager",
            quantity(355, "ml"),
            "355 ml; mass 355 x 1.01 = 358.55 g",
            {"basis_quantity": 355, "mass_g": 358.55},
        ),
        conversion_case(
            "ml_product_without_density",
            "A liquid whose label gives no density",
            "kombucha",
            quantity(473, "ml"),
            "mass 473 g at 1 g/ml, reported",
            {"mass_g": 473, "assumptions": ["density_defaulted"]},
        ),
        conversion_case(
            "state_omitted_is_basis",
            "Shrimp weighed thawed, its basis state (S4 step 3)",
            "shrimp",
            quantity(225, "g"),
            "basis 225 g thawed; stock leaves as sold: 225 / 0.85 = 264.70588 g",
            {"basis_quantity": 225, "stock_quantity": 225 / 0.85},
        ),
        conversion_case(
            "state_as_sold_to_basis",
            "Shrimp weighed frozen, converted to its thawed basis",
            "shrimp",
            quantity(300, "g", "as_sold"),
            "300 x 0.85 = 255 g thawed; stock 300 g",
            {"basis_quantity": 255, "stock_quantity": 300},
        ),
        conversion_case(
            "state_without_yield",
            "A prepared product with no yield_ratio",
            "rotisserie",
            quantity(223, "g"),
            "yield taken as 1, reported",
            {"stock_quantity": 223, "assumptions": ["yield_defaulted"]},
        ),
        conversion_case(
            "state_not_convertible",
            "Thawed weight of a product based prepared",
            "rotisserie",
            quantity(100, "g", "thawed"),
        ),
        conversion_case(
            "piece_without_piece_weight",
            "Pieces of a product without piece_weight_g",
            "tuna",
            quantity(2, "piece"),
        ),
        conversion_case(
            "package_without_size",
            "A package of a product without package_quantity",
            "shake",
            quantity(1, "package"),
        ),
        conversion_case("non_positive_quantity", "Zero is not a quantity", "egg", quantity(0, "g")),
        conversion_case("unknown_unit", "Units are a closed set (I3)", "egg", quantity(1, "oz")),
        conversion_case(
            "over_item_bound",
            "One item above 5,000 g (sane bounds)",
            "milk",
            quantity(6, "package"),
        ),
    ]
    return suite(
        "unit_conversion",
        "One logged quantity of a catalog product to its basis quantity, its measured mass and the "
        "stock that leaves, in the product's unit and as sold.",
        ["I3", "R1.15", "R1.16", "R2.3"],
        cases,
    )


# --- measured_pieces.json -------------------------------------------------------------------------


def pieces_case(cid, description, product, q, pieces, derivation=None, expect=None):
    out = run(
        ref.convert_measured_pieces, ref.CATALOG[product], q["value"], q["unit"], q["state"], pieces
    )
    if expect is not None:
        for k, x in expect.items():
            assert (out[k] == x) if isinstance(x, (str, list)) or x is None else close(out[k], x), (
                cid,
                k,
                out[k],
                x,
            )
    return case(
        cid, description, {"product": product, "quantity": q, "pieces": pieces}, out, derivation
    )


def measured_pieces() -> dict:
    cases = [
        pieces_case(
            "weight_for_values_pieces_for_stock",
            "Four tortillas weighed together: values from 131 g, four pieces leave the pantry",
            "tortilla",
            quantity(131, "g"),
            4,
            "basis 131 g (100 g basis), mass 131 g; stock 4 pieces, not 131 / 30 = 4.37",
            {"basis_quantity": 131, "mass_g": 131, "stock_quantity": 4, "stock_pieces": 4},
        ),
        pieces_case(
            "half_a_piece",
            "Half a piece weighed: the pantry loses half",
            "tortilla",
            quantity(16, "g"),
            0.5,
            "16 g is 32 g a piece, within 15-60; stock 0.5",
            {"basis_quantity": 16, "stock_quantity": 0.5},
        ),
        pieces_case(
            "piece_basis",
            "A product based in pieces: the basis still follows the weight",
            "shake",
            quantity(300, "g"),
            1,
            "300 / 330 = 0.909 of the basis piece; stock 1",
            {"basis_quantity": 300 / 330, "stock_quantity": 1},
        ),
        pieces_case(
            "at_the_lower_ratio",
            "Exactly half the piece weight a piece is accepted",
            "tortilla",
            quantity(30, "g"),
            2,
            "15 g a piece = 0.5 x 30",
            {"stock_quantity": 2},
        ),
        pieces_case(
            "slipped_digit",
            "40 pieces for 131 g is 3.3 g a piece: refused",
            "tortilla",
            quantity(131, "g"),
            40,
            "3.275 g < 15 g",
            {"error": "out_of_range"},
        ),
        pieces_case(
            "too_heavy_a_piece",
            "One piece of 61 g is more than twice 30 g: refused",
            "tortilla",
            quantity(61, "g"),
            1,
            "61 > 60",
            {"error": "out_of_range"},
        ),
        pieces_case(
            "product_in_grams",
            "Stock kept in grams has no whole pieces to count",
            "egg",
            quantity(120, "g"),
            2,
            None,
            {"error": "invalid_argument"},
        ),
        pieces_case(
            "weight_in_pieces",
            "Pieces with a quantity in pieces say nothing measured",
            "tortilla",
            quantity(4, "piece"),
            4,
            None,
            {"error": "invalid_argument"},
        ),
        pieces_case(
            "no_pieces",
            "Zero pieces is not a consumption",
            "tortilla",
            quantity(30, "g"),
            0,
            None,
            {"error": "invalid_argument"},
        ),
    ]
    return suite(
        "measured_pieces",
        "Whole pieces of a product counted in pieces, eaten and weighed: nutrients and mass from "
        "the weight, stock from the pieces.",
        ["R2.18"],
        cases,
    )


# --- day_total.json -------------------------------------------------------------------------------


def entry_json(e: ref.Entry) -> dict:
    q = quantity(e.quantity, e.unit, e.state)
    if e.product is None:
        return {
            "name": e.label,
            "quantity": q,
            "provenance": e.provenance,
            "nutrients": {n: e.free.get(n) for n in ref.CORE_NUTRIENTS} | e.free,
        }
    return {"product": e.product, "quantity": q, "provenance": e.provenance}


def day_case(cid, description, entries, target, derivation=None, expect=None):
    out = run(ref.day_total, entries, target)
    if expect is not None:
        for path, x in expect.items():
            got = out
            for k in path.split("."):
                got = got[k]
            assert got == x if x is None or isinstance(x, list) else close(got, x), (
                cid,
                path,
                got,
                x,
            )
    return case(
        cid,
        description,
        {"target": target, "entries": [entry_json(e) for e in entries]},
        out,
        derivation,
    )


def day_total() -> dict:
    E = ref.Entry
    rest = ref.TARGETS["rest"]
    cases = [
        day_case(
            cid, f"Scenario day {cid.split('_')[0].upper()} of section 1", entries, ref.TARGETS[t]
        )
        for cid, (entries, t) in ref.SCENARIO_DAYS.items()
    ]
    cases += [
        day_case(
            "empty_day",
            "Nothing logged yet",
            [],
            rest,
            "Totals 0, coverage undefined (null), remaining equals the target",
            {"totals.kcal.value": 0, "totals.kcal.coverage_pct": None, "remaining.kcal": 2000},
        ),
        day_case(
            "one_product",
            "One weighed product",
            [E("breakfast", "egg", 100, "g", "weighed")],
            rest,
            "100 g egg = 143 kcal, 12.6 g protein; coverage 100%; remaining 1857 kcal, 157.4 g, to max 187.4 g",
            {
                "totals.kcal.value": 143,
                "totals.protein_g.value": 12.6,
                "totals.kcal.coverage_pct": 100,
                "remaining.kcal": 1857,
                "remaining.protein_g": 157.4,
                "remaining.protein_g_to_max": 187.4,
            },
        ),
        day_case(
            "nutrient_unknown_everywhere",
            "Only a product whose protein is unknown (I4)",
            [E("snack", "gum", 10, "g", "weighed")],
            rest,
            "Protein is null, not 0, with coverage 0; energy 15 kcal at 100%",
            {
                "totals.protein_g.value": None,
                "totals.protein_g.coverage_pct": 0,
                "totals.kcal.value": 15,
                "remaining.protein_g": None,
            },
        ),
        day_case(
            "partial_coverage",
            "Coverage is the share of logged mass whose value is known",
            [E("lunch", "tuna", 90, "g", "weighed"), E("snack", "gum", 10, "g", "weighed")],
            rest,
            "Protein known for 90 of 100 g: coverage 90%, value 22.5 g; energy 99 + 15 = 114 kcal",
            {
                "totals.protein_g.coverage_pct": 90,
                "totals.protein_g.value": 22.5,
                "totals.kcal.value": 114,
            },
        ),
        day_case(
            "free_item_ml",
            "A free drink in millilitres counts at 1 g/ml for coverage",
            [
                E(
                    "dinner",
                    None,
                    500,
                    "ml",
                    "estimated_photo",
                    free={"kcal": 200},
                    label="Cocktail",
                ),
                E("dinner", "tuna", 500, "g", "weighed"),
            ],
            rest,
            "Protein known for the tuna's 500 g of 1000 g: 50%; the assumption names entry 0",
            {
                "totals.protein_g.coverage_pct": 50,
                "energy_split.estimated": 200,
                "energy_split.measured": 550,
                "assumptions": [{"code": "density_defaulted", "entry": 0}],
            },
        ),
        day_case(
            "free_item_weighed",
            "A free item cannot claim to be weighed (R1.7)",
            [E("lunch", None, 300, "g", "weighed", free={"kcal": 500}, label="Sandwich")],
            rest,
        ),
        day_case(
            "free_item_in_pieces",
            "A free item has no piece weight",
            [
                E(
                    "lunch",
                    None,
                    2,
                    "piece",
                    "estimated_description",
                    free={"kcal": 400},
                    label="Tacos",
                )
            ],
            rest,
        ),
        day_case(
            "label_fields_partial",
            "Label fields total with their own coverage and no target",
            [
                E("breakfast", "bacon", 50, "g", "weighed"),
                E("breakfast", "egg", 150, "g", "weighed"),
            ],
            rest,
            "Sodium known for the bacon's 50 of 200 g: 750 mg at 25% coverage",
            {"totals.sodium_mg.value": 750, "totals.sodium_mg.coverage_pct": 25},
        ),
        day_case(
            "free_item_label_field",
            "A free item estimates the core four only (R4.12)",
            [
                E(
                    "snack",
                    None,
                    100,
                    "g",
                    "estimated_photo",
                    free={"kcal": 400, "sugars_g": 30},
                    label="Cake",
                )
            ],
            rest,
        ),
        day_case(
            "over_target",
            "Remaining goes negative when over",
            [E("lunch", "shrimp", 1000, "g", "weighed")],
            rest,
            "1000 g shrimp = 850 kcal and 200 g protein: 30 g over the target, 0 to the ceiling",
            {"remaining.protein_g": -30, "remaining.protein_g_to_max": 0},
        ),
    ]
    return suite(
        "day_total",
        "A day's entries to totals per nutrient with coverage, energy measured against estimated, "
        "and what remains against the target and the protein ceiling. Values are unrounded.",
        ["I1", "I3", "I4", "I5", "R1.1", "R1.7", "R1.15", "R1.16", "R2.6", "R4.12"],
        cases,
    )


# --- weight_trend.json ----------------------------------------------------------------------------


def trend_case(cid, description, weights, derivation=None, expect=None):
    out = {"trend": ref.weight_trend(weights)}
    if expect is not None:
        assert all(
            (a is None and b is None) or close(a, b)
            for a, b in zip(out["trend"], expect, strict=True)
        ), cid
    return case(cid, description, {"weights_kg": weights}, out, derivation)


def weight_trend() -> dict:
    cases = [
        trend_case(
            "first_weight_starts_trend",
            "The trend starts at the first weight",
            [80.0],
            "trend = 80",
            [80.0],
        ),
        trend_case(
            "step",
            "A step moves the trend by 10% of the gap each day",
            [80.0, 81.0, 81.0],
            "80; 80 + 0.1 x 1 = 80.1; 80.1 + 0.1 x 0.9 = 80.19",
            [80.0, 80.1, 80.19],
        ),
        trend_case(
            "gap_carries",
            "A day without a weight carries the trend",
            [80.0, None, 81.0],
            "80; 80; 80.1",
            [80.0, 80.0, 80.1],
        ),
        trend_case(
            "leading_gap",
            "No trend before the first weight",
            [None, None, 79.5],
            "null, null, 79.5",
            [None, None, 79.5],
        ),
        trend_case(
            "noisy_two_weeks",
            "Daily noise around a slow loss",
            [round(81 - 0.08 * i + 0.5 * math.sin(1.7 * i), 1) for i in range(14)],
        ),
    ]
    return suite(
        "weight_trend",
        "Daily weights, one per consecutive diet day (null when none counts), to the smoothed trend "
        "at 10%.",
        ["Architecture section 5, rule 1", "R1.13"],
        cases,
    )


# --- weight_average.json --------------------------------------------------------------------------


def average_case(cid, description, values, window, derivation=None, expect=None):
    out = {
        "moving_average": run(ref.moving_average, values, window),
        "window_change": run(ref.window_change, values, window),
    }
    if expect is not None:
        for k, x in expect.items():
            assert same(out[k], x), (cid, k, out[k])
    return case(cid, description, {"values": values, "window_days": window}, out, derivation)


def same(a, b) -> bool:
    """Equal, with numbers within the tolerance at any depth."""
    if isinstance(b, dict):
        return isinstance(a, dict) and a.keys() == b.keys() and all(same(a[k], b[k]) for k in b)
    if isinstance(b, list):
        return isinstance(a, list) and len(a) == len(b) and all(map(same, a, b))
    if isinstance(b, float) and not isinstance(a, bool) and isinstance(a, (int, float)):
        return close(a, b)
    return a == b


def weight_average() -> dict:
    two_weeks = [80.0, 80.4, None, 79.8, 80.2, 80.0, 79.6, 79.9, 79.5, None, 79.7, 79.3, 79.6, 79.1]
    cases = [
        average_case(
            "gaps_average_what_is_there",
            "Days without a weigh-in leave the mean to the rest, and say how many entered",
            [80.0, None, 81.0, None],
            3,
            "80 (1); 80 (1); 80.5 (2); 81 (1). Fewer than 6 days: no window change",
            {
                "moving_average": [
                    {"mean": 80.0, "n": 1},
                    {"mean": 80.0, "n": 1},
                    {"mean": 80.5, "n": 2},
                    {"mean": 81.0, "n": 1},
                ],
                "window_change": {"error": "invalid_argument"},
            },
        ),
        average_case(
            "two_weeks_rate",
            "Two 7-day windows: the rate is their difference per week",
            two_weeks,
            7,
            "previous 80.0, 80.4, 79.8, 80.2, 80.0, 79.6 = 480.0 / 6 = 80.0; current 79.9, 79.5, "
            "79.7, 79.3, 79.6, 79.1 = 477.1 / 6 = 79.5167; -0.4833 over 7 days = -0.4833 kg a week",
            {
                "window_change": {
                    "current": {"mean": 477.1 / 6, "n": 6},
                    "previous": {"mean": 80.0, "n": 6},
                    "difference": 477.1 / 6 - 80.0,
                    "per_week": 477.1 / 6 - 80.0,
                }
            },
        ),
        average_case(
            "too_few_for_a_rate",
            "A window with two weigh-ins has a mean but no rate",
            [80.0, None, None, 80.5, 79.0, 79.5, 79.2],
            3,
            "current 79.0, 79.5, 79.2 (3); previous null, null, 80.5 (1): "
            "difference 79.2333 - 80.5, rate null",
            {
                "window_change": {
                    "current": {"mean": 237.7 / 3, "n": 3},
                    "previous": {"mean": 80.5, "n": 1},
                    "difference": 237.7 / 3 - 80.5,
                    "per_week": None,
                }
            },
        ),
        average_case(
            "empty_window",
            "A window without weigh-ins has no mean",
            [None, None, None, 80.0, 80.2, 80.4],
            3,
            "previous mean null, n 0; difference and rate null",
        ),
        average_case(
            "window_out_of_bounds",
            "A window of 2 days is refused",
            [80.0, 80.1, 80.2, 80.3],
            2,
            None,
            {
                "moving_average": {"error": "invalid_argument"},
                "window_change": {"error": "invalid_argument"},
            },
        ),
    ]
    return suite(
        "weight_average",
        "Counting weigh-ins, one value per consecutive diet day (null when none counts), to the "
        "trailing mean of a window with its count, and the last window against the one before.",
        ["R2.20"],
        cases,
    )


# --- expenditure.json -----------------------------------------------------------------------------

PROFILE = {"sex": "male", "birth_date": date(1994, 3, 9), "height_cm": 178, "activity_factor": 1.55}
START = date(2026, 9, 1)


def series(n: int, weight, intake, flags=None) -> list[dict]:
    out = []
    for i in range(n):
        d = {"day": START + timedelta(i), "weight_kg": weight(i), "intake_kcal": intake(i)}
        if flags and i in flags:
            d["flags"] = flags[i]
        out.append(d)
    return out


def jsonable(x):
    if isinstance(x, date):
        return x.isoformat()
    if isinstance(x, dict):
        return {k: jsonable(v) for k, v in x.items()}
    if isinstance(x, list):
        return [jsonable(v) for v in x]
    return x


def expenditure_case(cid, description, days, as_of, derivation=None, expect=None):
    out = run(ref.expenditure, days, as_of, PROFILE)
    if expect is not None:
        for k, x in expect.items():
            assert out[k] == x if isinstance(x, (str, list)) else close(out[k], x), (
                cid,
                k,
                out[k],
                x,
            )
    input_ = {"as_of": as_of, "profile": PROFILE, "days": days}
    return case(cid, description, jsonable(input_), out, derivation)


def noisy(i):
    return round(82 - 0.07 * i + 0.4 * math.sin(1.7 * i), 1)


def expenditure() -> dict:
    as_of = START + timedelta(60)
    cases = [
        expenditure_case(
            "flat_weight",
            "Stable weight: expenditure equals mean intake",
            series(40, lambda i: 80.0, lambda i: 2500),
            START + timedelta(40),
            "Trend flat at 80, slope 0, so 2500 - 0 x 7700 = 2500",
            {"method": "adaptive", "kcal": 2500, "trend_slope_kg_per_day": 0},
        ),
        expenditure_case(
            "steady_loss",
            "A noisy loss of about 0.5 kg a week",
            series(60, noisy, lambda i: 2300 + 150 * (i % 3 == 0)),
            as_of,
        ),
        expenditure_case(
            "missing_intake",
            "Days without intake are left out of the mean and counted",
            series(60, noisy, lambda i: None if i in (45, 50, 51) else 2300),
            as_of,
            "Mean over 25 logged days of 2300 = 2300",
            {"intake_days": 25, "mean_intake_kcal": 2300},
        ),
        expenditure_case(
            "flagged_window",
            "Flagged days are reported, not dropped",
            series(60, noisy, lambda i: 2300, {40: ["travel"], 41: ["travel"]}),
            as_of,
            None,
            {"flagged_days": ["2026-10-11", "2026-10-12"], "intake_days": 28},
        ),
        expenditure_case(
            "too_few_days_prior",
            "Under 28 days: Mifflin-St Jeor times the activity factor",
            series(20, lambda i: 80.0, lambda i: 2500),
            START + timedelta(20),
            "RMR 10 x 80 + 6.25 x 178 - 5 x 32 + 5 = 1757.5; x 1.55 = 2724.125",
            {"method": "prior", "rmr_kcal": 1757.5, "kcal": 2724.125, "age_years": 32},
        ),
        expenditure_case(
            "trend_starts_inside_window",
            "The first weigh-in falls inside the window: prior",
            series(40, lambda i: None if i < 20 else 80.0, lambda i: 2500),
            START + timedelta(40),
            None,
            {"method": "prior"},
        ),
        expenditure_case(
            "no_weight_at_all",
            "The prior needs a weight",
            series(10, lambda i: None, lambda i: 2500),
            START + timedelta(10),
        ),
    ]
    return suite(
        "expenditure",
        "Daily weights and intake up to the day before as_of, to energy expenditure over the last "
        "28 complete days, or the prior with fewer.",
        ["Architecture section 5, rules 2-3"],
        cases,
    )


# --- targets.json ---------------------------------------------------------------------------------

SETTINGS = {
    "rate_pct_per_week": 0.75,
    "protein_g_per_kg": 2.1,
    "protein_g_max": 200,
    "offsets": {"rest": 0, "strength": 450, "cardio": 350},
    "weekly_pattern": {"rest": 2, "strength": 4, "cardio": 1},
}
AS_OF = date(2026, 12, 1)


def targets_case(
    cid, description, exp_kcal, weight, settings=None, previous=None, derivation=None, expect=None
):
    settings = {**SETTINGS, **(settings or {})}
    out = run(ref.propose_targets, exp_kcal, weight, settings, AS_OF, previous)
    if expect is not None:
        for path, x in expect.items():
            got = out
            for k in path.split("."):
                got = got[k]
            assert got == x if isinstance(x, (str, list)) else close(got, x), (cid, path, got, x)
    input_ = {
        "operation": "propose",
        "as_of": AS_OF.isoformat(),
        "expenditure_kcal": exp_kcal,
        "trend_weight_kg": weight,
        "settings": settings,
        "previous": previous,
    }
    return case(cid, description, input_, out, derivation)


def respread_case(cid, description, previous, pattern, derivation=None, expect=None):
    settings = {**SETTINGS, "weekly_pattern": pattern}
    out = run(ref.respread_targets, previous, settings, AS_OF)
    if expect is not None:
        for path, x in expect.items():
            got = out
            for k in path.split("."):
                got = got[k]
            assert got == x if isinstance(x, (str, list)) else close(got, x), (cid, path, got, x)
    return case(
        cid,
        description,
        {
            "operation": "respread",
            "as_of": AS_OF.isoformat(),
            "settings": settings,
            "previous": previous,
        },
        out,
        derivation,
    )


def targets() -> dict:
    prev = {
        "effective_from": "2026-11-10",
        "weekly_pattern": SETTINGS["weekly_pattern"],
        "kcal": {"rest": 2000, "strength": 2450, "cardio": 2350},
        "protein_g": 170,
        "trend_weight_kg": 81.0,
    }
    cases = [
        targets_case(
            "first_set",
            "No previous set: rate, spread over day types, protein and fat floor",
            3000,
            81.0,
            derivation=(
                "deficit 0.75% x 81 x 7700 / 7 = 668.25; weekly 2331.75; offsets average "
                "(4 x 450 + 350) / 7 = 307.142857; rest 2024.607 -> 2000, strength 2474.607 -> 2450, "
                "cardio 2374.607 -> 2350; protein 2.1 x 81 = 170.1 -> 170; fat rest 0.2 x 2000 / 9 = "
                "44.4 -> 44; ceiling bound rest min(2.5 x 81 = 202.5, 0.35 x 2000 / 4 = 175) -> 175, "
                "strength min(202.5, 214.4) -> 202, cardio min(202.5, 205.6) -> 202, so the 200 g ceiling "
                "holds except on rest days"
            ),
            expect={
                "targets.rest.kcal": 2000,
                "targets.strength.kcal": 2450,
                "targets.cardio.kcal": 2350,
                "targets.rest.protein_g": 170,
                "targets.rest.fat_g_min": 44,
                "targets.rest.protein_g_max": 175,
                "targets.strength.protein_g_max": 200,
                "adjustments": ["protein_max_bounded"],
            },
        ),
        targets_case(
            "rate_clamped",
            "A rate above 1% a week is clamped",
            3000,
            81.0,
            {"rate_pct_per_week": 1.5},
            derivation="rest 1800 kcal: 0.35 x 1800 / 4 = 157.5 -> 157 g bounds both the ceiling and the target",
            expect={
                "rate_pct_per_week": 1.0,
                "targets.rest.protein_g": 157,
                "targets.rest.protein_g_max": 157,
                "adjustments": ["rate_clamped", "protein_max_bounded", "protein_bounded"],
            },
        ),
        targets_case(
            "change_within_cap",
            "A change under 150 kcal in the weekly average passes",
            3000,
            81.0,
            previous=prev,
            derivation=(
                "previous weekly (2 x 2000 + 4 x 2450 + 2350) / 7 = 2307.142857; the new 2331.75 is within "
                "150 of it"
            ),
            expect={"adjustments": ["protein_max_bounded"]},
        ),
        targets_case(
            "change_capped_down",
            "A drop larger than 150 kcal is capped",
            2700,
            81.0,
            previous=prev,
            derivation="new weekly 2031.75 < 2307.14 - 150 = 2157.14, so weekly = 2157.142857",
            expect={
                "weekly_kcal_unrounded": 2307.142857142857 - 150,
                "adjustments": ["change_capped", "protein_max_bounded", "protein_bounded"],
            },
        ),
        targets_case(
            "not_due",
            "Less than 14 days after the previous set",
            3000,
            81.0,
            previous={**prev, "effective_from": "2026-11-20"},
            derivation="2026-11-20 + 14 days = 2026-12-04 > as_of",
            expect={"status": "not_due", "next_due": "2026-12-04"},
        ),
        targets_case(
            "floor_applied",
            "No day type goes under 1,500 kcal",
            1900,
            60.0,
            derivation="deficit 0.75% x 60 x 7700 / 7 = 495; weekly 1405; rest 1097.86 -> 1500",
            expect={
                "targets.rest.kcal": 1500,
                "targets.rest.protein_g_max": 131,
                "adjustments": ["floor_applied", "protein_max_bounded"],
            },
        ),
        targets_case(
            "protein_clamped",
            "Protein per kg outside 1.6-2.2 is clamped",
            3000,
            81.0,
            {"protein_g_per_kg": 2.6},
            derivation=(
                "2.2 x 81 = 178.2 -> 178 on strength; on rest the 175 g energy bound lowers it to 175"
            ),
            expect={
                "targets.strength.protein_g": 178,
                "targets.rest.protein_g": 175,
                "adjustments": ["protein_clamped", "protein_max_bounded", "protein_bounded"],
            },
        ),
        targets_case(
            "ceiling_below_target",
            "The protein ceiling cannot sit under the target",
            3000,
            81.0,
            {"protein_g_max": 160},
        ),
        targets_case(
            "pattern_not_a_week",
            "The weekly pattern must cover 7 days",
            3000,
            81.0,
            {"weekly_pattern": {"rest": 2, "strength": 3, "cardio": 1}},
        ),
        respread_case(
            "respread_fewer_strength_days",
            "The routine drops a strength day: same weekly energy, re-spread, even within 14 days",
            prev,
            {"rest": 3, "strength": 3, "cardio": 1},
            derivation=(
                "weekly (2 x 2000 + 4 x 2450 + 2350) / 7 = 2307.142857 is kept; offsets average "
                "(3 x 450 + 350) / 7 = 242.857143; rest 2064.29 -> 2050, strength 2514.29 -> 2500, "
                "cardio 2414.29 -> 2400; protein stays 170"
            ),
            expect={
                "targets.rest.kcal": 2050,
                "targets.strength.kcal": 2500,
                "targets.cardio.kcal": 2400,
                "targets.rest.protein_g": 170,
                "targets.rest.protein_g_max": 179,
                "adjustments": ["respread", "protein_max_bounded"],
            },
        ),
        respread_case(
            "respread_same_pattern",
            "A respread needs a changed pattern",
            prev,
            SETTINGS["weekly_pattern"],
        ),
    ]
    return suite(
        "targets",
        "propose: expenditure and trend weight to a target set per day type, within the bounds and "
        "the cadence, or not_due. respread: a new weekly pattern re-spreads the weekly average of the "
        "set in force. kcal round to 50, grams to 1, ties up.",
        ["Architecture section 5, rules 4-6", "I10", "R2.6"],
        cases,
    )


# --- solver.json ----------------------------------------------------------------------------------


def solver_case(cid, description, fixed, solve, goal, bounds, derivation=None, expect=None):
    out = run(ref.solve_meal, fixed, solve, goal, bounds)
    if expect is not None:
        for path, x in expect.items():
            got = out
            for k in path.split("."):
                got = got[int(k)] if k.isdigit() else got[k]
            assert got == x if isinstance(x, str) else close(got, x), (cid, path, got, x)
    return case(
        cid,
        description,
        {
            "fixed": [entry_json(e) for e in fixed],
            "solve": [
                {"product": e.product, "quantity": quantity(e.quantity, e.unit)} for e in solve
            ],
            "goal": goal,
            "bounds": bounds,
        },
        out,
        derivation,
    )


def solver() -> dict:
    E = ref.Entry
    planned = ref.day_total(ref.S1_PLANNED_BREAKFAST, ref.TARGETS["rest"])["totals"]
    energy = {"kcal": planned["kcal"]["value"]}
    both = energy | {"protein_g": planned["protein_g"]["value"]}

    def egg(n=4):
        return E("breakfast", "egg", n, "piece", "weighed")

    def boneless(g=100):
        return E("breakfast", "boneless", g, "g", "weighed")

    cases = [
        solver_case(
            "s1_eggs_fixed_energy",
            "S1 step 2: bread dropped, 4 eggs fixed, boneless solved for the planned energy",
            [egg()],
            [boneless()],
            energy,
            {},
            "Planned breakfast 755.2 kcal. 4 eggs = 240 g = 343.2 kcal; boneless (755.2 - 343.2) / 2.3 "
            "= 179.13 g, rounded to 179 g = 411.7 kcal; residual 755.2 - 754.9 = 0.3 kcal",
            {"items.0.exact": 412 / 2.3, "items.0.rounded": 179, "residual.kcal": 0.3},
        ),
        solver_case(
            "s1_energy_and_protein",
            "S1 step 2, the alternative: eggs and boneless both solved for energy and protein",
            [],
            [egg(), boneless()],
            both,
            {},
            "Two goals, two items: the exact 2 x 2 system. Eggs 1.88 pieces -> 2, boneless 258.3 g -> 258",
            {"items.0.rounded": 2, "items.1.rounded": 258},
        ),
        solver_case(
            "energy_scales_evenly",
            "Two items, energy only: weighted by planned energy, both move by the same factor",
            [],
            [egg(), boneless()],
            energy,
            {},
            "Planned 4 eggs = 343.2 kcal and 100 g boneless = 230 kcal, 573.2 kcal. Factor "
            "755.2 / 573.2 = 1.3175: eggs 5.270 pieces -> 5, boneless 131.75 g -> 132",
            {
                "items.0.exact": 4 * 755.2 / 573.2,
                "items.1.exact": 100 * 755.2 / 573.2,
                "items.0.rounded": 5,
                "items.1.rounded": 132,
            },
        ),
        solver_case(
            "bound_takes_over",
            "A maximum on the boneless: it stays at the bound and the eggs make up the rest",
            [],
            [egg(), boneless()],
            energy,
            {"boneless": {"max": 110}},
            "Unbounded, boneless would be 131.75 g > 110: fixed at 110 g = 253 kcal; eggs "
            "(755.2 - 253) / 85.8 = 5.853 pieces -> 6",
            {"items.1.exact": 110, "items.0.exact": (755.2 - 253) / 85.8, "items.0.rounded": 6},
        ),
        solver_case(
            "bound_in_the_way",
            "Energy and protein with the boneless capped: one free item cannot meet two goals",
            [],
            [egg(), boneless()],
            both,
            {"boneless": {"max": 200}},
            "Exact boneless 258.3 g > 200; with it fixed, the eggs alone cannot meet two goals",
            {"no_solution": "bound_in_the_way"},
        ),
        solver_case(
            "no_non_negative_solution",
            "A goal no non-negative mix reaches: much energy, almost no protein",
            [],
            [egg(), boneless()],
            {"kcal": 900, "protein_g": 10},
            {},
            "Both products carry more protein per kcal than 10 / 900; the exact system needs a negative "
            "quantity",
            {"no_solution": "no_non_negative_solution"},
        ),
        solver_case(
            "fewer_items_than_goals",
            "One item to solve and two goals",
            [],
            [egg()],
            both,
            {},
            expect={"no_solution": "fewer_items_than_goals"},
        ),
        solver_case(
            "dependent_goals",
            "The same product twice: its columns are proportional, so two goals cannot be split",
            [],
            [E("breakfast", "egg", 240, "g", "weighed"), egg()],
            both,
            {},
            expect={"no_solution": "dependent_goals"},
        ),
    ]
    return suite(
        "solver",
        "The meal solver of propose_plan: quantities of the items to solve so the meal meets a goal, "
        "least relative change when items outnumber goals, bounds as an active set, rounding half up "
        "to whole grams, millilitres and pieces.",
        ["R1.2", "R2.8", "R3.2"],
        cases,
    )


# --- body_progress.json ---------------------------------------------------------------------------


def body_progress() -> dict:
    def change(cid, description, start, end, want, derivation):
        a, b = ({"weight_kg": w, "fat_pct": f} for w, f in (start, end))
        out = ref.body_change(a, b)
        for k, x in want.items():
            assert out[k] == x if x is None else close(out[k], x), (cid, k, out)
        return case(cid, description, {"start": a, "end": b}, {"change": out}, derivation)

    def pace(cid, description, averages, want, derivation):
        out = ref.weekly_pace(averages)
        assert [(p["from"], p["to"]) for p in out] == [w[:2] for w in want], (cid, out)
        assert all(close(p["per_week"], w[2]) for p, w in zip(out, want, strict=True)), (cid, out)
        return case(cid, description, {"averages": averages}, {"pace": out}, derivation)

    def line(days, start, per_day):
        return [start + per_day * i for i in range(days)]

    gap = line(57, 70, -0.05)
    gap[28] = None
    cases = [
        change("mostly_fat", "Most of the loss was fat", (80, 25), (75, 21),
               {"weight_kg": -5, "fat_kg": -4.25, "lean_kg": -0.75, "fat_share_pct": 85},
               "20 kg of fat to 15.75 kg; 4.25 / 5 = 85%"),
        change("more_fat_than_weight", "Fat down more than weight: all of it was fat", (70, 25),
               (68.5, 22), {"fat_kg": -2.43, "lean_kg": 0.93, "fat_share_pct": 100},
               "17.5 kg to 15.07 kg = -2.43 kg against -1.5 kg of weight: 162%, shown as 100"),
        change("too_little", "Half a kilo is noise", (70, 25), (69.5, 24.5),
               {"weight_kg": -0.5, "fat_share_pct": None}, "Under 1 kg lost"),
        change("gained", "A gain has no share", (70, 20), (72, 20),
               {"weight_kg": 2, "fat_kg": 0.4, "lean_kg": 1.6, "fat_share_pct": None},
               "20% of 2 kg = 0.4 kg"),
        change("fat_up", "Weight down and fat up", (70, 20), (68, 21),
               {"fat_kg": 0.28, "lean_kg": -2.28, "fat_share_pct": None}, "14 kg to 14.28 kg"),
        pace("two_blocks", "Nine weeks hold two blocks", line(63, 80, -0.1),
             [(6, 34, -0.7), (34, 62, -0.7)], "0.1 kg a day is 0.7 kg a week"),
        pace("four_at_most", "Only the last four blocks", line(200, 80, 0.02),
             [(87, 115, 0.14), (115, 143, 0.14), (143, 171, 0.14), (171, 199, 0.14)],
             "0.02 kg a day is 0.14 kg a week"),
        pace("gap", "No average where two blocks meet: neither is told", gap, [],
             "Both blocks have day 28 at one end"),
        pace("too_short", "Less than four weeks", line(28, 80, -0.1), [], "28 days span 27"),
    ]  # fmt: skip
    return suite(
        "body_progress",
        "What a change of weight was made of, from two moving averages, and the weekly pace in "
        "blocks of four weeks.",
        ["R9.23"],
        cases,
    )


# --- label_check.json ----------------------------------------------------------------------------


def label_check() -> dict:
    def one(cid, description, basis, figures, want, derivation):
        figures = dict(zip(ref.MAX_PER_100, figures, strict=True))
        out = ref.label_check(basis, figures)
        over, energy, mismatch = want
        assert (out["over"], out["mismatch"]) == (over, mismatch), (cid, out)
        same = (
            out["energy_from_macros"] is energy
            if energy is None
            else close(out["energy_from_macros"], energy)
        )
        assert same, (cid, out)
        return case(cid, description, {"basis_g": basis, "figures": figures}, out, derivation)

    cases = [
        one("agrees", "A portion whose macros explain its energy", 30, (99, 1.5, 0, 23.4),
            ([], 99.6, False), "4 x 1.5 + 9 x 0 + 4 x 23.4 = 99.6; 330 kcal per 100 g"),
        one("another_column", "Energy of the package and macros of the portion", 30,
            (260, 1.5, 0, 23.4), ([], 99.6, True), "260 against 99.6; 866.7 kcal per 100 g is still possible"),
        one("wrong_basis", "Figures per 100 g typed on a portion", 30, (400, 5, 20, 50),
            (["kcal", "carbs_g"], 400, False), "1,333 kcal and 166.7 g of carbohydrates per 100 g"),
        one("at_the_limit", "Pure fat reaches the limits and does not pass them", 100,
            (900, 0, 100, 0), ([], 900, False), "9 x 100 = 900"),
        one("just_inside", "15% exactly is not a mismatch", 100, (100, 0, 0, 21.25),
            ([], 85, False), "4 x 21.25 = 85; 15 away, and 15% of 100 is 15"),
        one("unknown", "An unknown figure: the rest is judged, the energy is not compared", 10,
            (40, None, 12, 1), (["fat_g"], None, False), "12 g of fat in 10 g"),
        one("water", "Nothing in it", 240, (0, 0, 0, 0), ([], 0, False), "0 against 0"),
    ]  # fmt: skip
    return suite(
        "label_check",
        "What a label's figures cannot be: more than a food can hold, or an energy its macros do "
        "not explain.",
        ["R9.27"],
        cases,
    )


# --- plan_cut.json --------------------------------------------------------------------------------


def cut_case(cid, description, excess, meals, cuts, left, derivation, over_g=0.0, snack=False):
    lines = [
        [
            {"product": p, "unit": u, "quantity": q[0], "planned": q[-1], "optional": False}
            for p, u, *q in meal
        ]
        for meal in meals
    ]  # fmt: skip
    if snack:  # the last meal
        lines[-1] = [line | {"optional": True} for line in lines[-1]]
    out = run(ref.cut_plan, excess, lines, over_g)
    got = [(c["meal"], c["line"], c["quantity"]) for c in out["cuts"]]
    assert got == cuts, (cid, out)
    assert close(out["left_kcal"], left), (cid, out)
    assert close(out["left_protein_g"], 0), (cid, out)
    given = {"excess_kcal": excess, "excess_protein_g": over_g, "meals": lines}
    return case(cid, description, given, out, derivation)


def plan_cut() -> dict:
    # kcal per unit: tuna 1.1, bread 2.6, yogurt 0.95, gum 1.5 (protein unknown), tortilla 65.4.
    tuna_and_bread = [("tuna", "g", 200), ("linseed_bread", "g", 100)]
    cases = [
        cut_case(
            "least_protein_first", "The bread gives before the tuna", 100, [tuna_and_bread],
            [(0, 1, 60)], 0,
            "100 / 2.6 = 38.46 g: 61.54 goes down to the step, 60 g",
        ),
        cut_case(
            "never_under_half", "The bread stops at half and the tuna gives the rest", 200,
            [tuna_and_bread], [(0, 1, 50), (0, 0, 135)], 0,
            "Bread 50 g = 130 kcal; the other 70 / 1.1 = 63.64 g of tuna: 136.36 -> 135 g",
        ),
        cut_case(
            "last_meal_first", "Dinner gives what it can, then the meal before it", 200,
            [tuna_and_bread, [("yogurt", "g", 200)]], [(1, 0, 100), (0, 1, 55)], 0,
            "Yogurt 100 g = 95 kcal; the other 105 / 2.6 = 40.38 g of bread: 59.62 -> 55 g",
        ),
        cut_case(
            "not_enough", "All that can give has given and the day still ends above", 300,
            [[("yogurt", "g", 200)]], [(0, 0, 100)], 205,
            "300 - 95 = 205 kcal",
        ),
        cut_case(
            "cut_before", "Half is of the first plan, not of what an earlier cut left", 300,
            [[("yogurt", "g", 150, 200)]], [(0, 0, 100)], 252.5,
            "50 g x 0.95 = 47.5 kcal; 300 - 47.5 = 252.5",
        ),
        cut_case(
            "too_little_to_gain", "A line that would save less than 25 kcal is left alone", 100,
            [[("yogurt", "g", 40)]], [], 100,
            "20 g x 0.95 = 19 kcal",
        ),
        cut_case(
            "whole_pieces", "Pieces are not split", 70, [[("tortilla", "piece", 4)]],
            [(0, 0, 2)], 0,
            "70 / 65.4 = 1.07 pieces: 2.93 -> 2",
        ),
        cut_case(
            "half_of_an_odd_number", "Half of three pieces is two", 500, [[("tortilla", "piece", 3)]],
            [(0, 0, 2)], 434.6,
            "500 - 65.4 = 434.6 kcal",
        ),
        cut_case(
            "nothing_to_cut", "Unknown protein and whole packages stay as planned", 100,
            [[("gum", "g", 100), ("tuna", "package", 1)]], [], 100,
            "Neither line can give",
        ),
        cut_case(
            "no_meals_left", "Everything was weighed or eaten", 50, [], [], 50,
            "Nothing is left to cut",
        ),
        cut_case(
            "snack_leaves_whole", "A snack goes before dinner gives anything, and all of it", 150,
            [tuna_and_bread, [("yogurt", "g", 200)]], [(1, 0, 0)], 0,
            "150 / 0.95 = 157.9 g of 200, under half: it leaves. 190 kcal saved", snack=True,
        ),
        cut_case(
            "snack_gives_a_part", "What is over fits in half of the snack, so half stays", 80,
            [tuna_and_bread, [("yogurt", "g", 200)]], [(1, 0, 115)], 0,
            "80 / 0.95 = 84.2 g: 115.8 -> 115 g", snack=True,
        ),
        cut_case(
            "snack_then_dinner", "The snack leaves and the bread gives what is still over", 320,
            [tuna_and_bread, [("yogurt", "g", 200)]], [(1, 0, 0), (0, 1, 50)], 0,
            "320 - 190 = 130 kcal = 50 g of bread", snack=True,
        ),
        cut_case(
            "protein_over_its_ceiling", "The tuna gives, not the bread, though energy is fine", 0,
            [tuna_and_bread], [(0, 0, 160)], 0,
            "9 / 0.25 = 36 g of tuna: 164 -> 160 g", over_g=9,
        ),
        cut_case(
            "protein_and_energy", "What the protein saved counts for the energy", 100,
            [tuna_and_bread], [(0, 0, 160), (0, 1, 75)], 0,
            "40 g of tuna saved 44 kcal; the other 56 / 2.6 = 21.5 g of bread: 78.5 -> 75 g",
            over_g=9,
        ),
    ]  # fmt: skip
    return suite(
        "plan_cut",
        "Eating more than planned: what the meals still to be weighed go down to. The last meal "
        "first, the least protein per kcal first, never under half of what was first planned; a "
        "snack or a treat goes before, and whole. Protein over its ceiling goes first of all.",
        ["R9.20"],
        cases,
    )


# --- stock.json -----------------------------------------------------------------------------------


def move_case(cid, description, product, on_hand, op, derivation=None, expect=None):
    out = run(ref.stock_move, product, on_hand, op)
    if expect is not None:
        for k, x in expect.items():
            got = out[k]
            assert got == x if isinstance(x, (str, list)) or x is None else close(got, x), (
                cid, k, got, x,
            )  # fmt: skip
    return case(
        cid, description, {"move": {"product": product, "on_hand": on_hand, "op": op}}, out,
        derivation,
    )  # fmt: skip


def list_case(cid, description, planned, on_hand, derivation=None, expect=None):
    out = run(ref.shopping_list, planned, on_hand)
    if expect is not None:
        assert out == expect, (cid, out)
    return case(
        cid, description, {"shopping_list": {"planned": planned, "on_hand": on_hand}},
        {"rows": out} if isinstance(out, list) else out, derivation,
    )  # fmt: skip


def stock() -> dict:
    def g(value):
        return quantity(value, "g")

    def pcs(value):
        return quantity(value, "piece")

    cases = [
        move_case(
            "s5_purchase_matches_the_stated_total",
            "S5 step 1: 'I bought 29 eggs; with the one left that's 30'",
            "egg",
            60,
            {"kind": "purchase", "quantity": pcs(29), "stated_total": pcs(30)},
            "29 x 60 g = 1740 g; 60 + 1740 = 1800 g = 30 pieces = 1 package of 1800 g; matches",
            {"movement": 1740, "stock": 1800, "pieces": 30, "packages": 1, "warnings": []},
        ),
        move_case(
            "purchase_stated_total_off_by_one",
            "The same purchase with no egg left: the stated 30 is a whole piece off",
            "egg",
            0,
            {"kind": "purchase", "quantity": pcs(29), "stated_total": pcs(30)},
            "Stock 29 pieces against a stated 30: 1 piece > 0.5, reported",
            {"stock": 1740, "warnings": ["stated_total_mismatch"]},
        ),
        move_case(
            "s5_purchase_prepared",
            "S5 step 6: rotisserie chicken bought prepared, the product's basis state",
            "rotisserie",
            0,
            {"kind": "purchase", "quantity": quantity(408, "g", "prepared")},
        ),
        move_case(
            "purchase_without_a_state_is_as_sold",
            "Frozen shrimp bought by the bag weight, no state said: as sold, not the thawed basis",
            "shrimp",
            0,
            {"kind": "purchase", "quantity": g(1000)},
            "1000 g as sold, stock 1000 g; read as thawed it would have been 1000 / 0.85 = 1176.5 g",
            {"movement": 1000, "stock": 1000},
        ),
        move_case(
            "purchase_over_the_movement_bound",
            "A purchase beyond 50 kg is refused (R3.14)",
            "egg",
            0,
            {"kind": "purchase", "quantity": g(60000)},
            expect={},
        ),
        move_case(
            "s2_recount_one_piece",
            "S2 step 8: 8 new buns and 5 left, recounted as 13 pieces against 12 computed",
            "bun",
            12 * 62,
            {"kind": "recount", "counted": pcs(13)},
            "13 x 62 = 806 g; 806 - 744 = +62 g = +1 piece, not over 1 piece: no warning",
            {"movement": 62, "stock": 806, "pieces": 13, "warnings": []},
        ),
        move_case(
            "recount_to_zero",
            "Nothing left: a count of zero takes the computed stock out (R1.5, 2026-11-21)",
            "bun",
            12 * 62,
            {"kind": "recount", "counted": pcs(0)},
            "0 - 744 = -744 g, 12 pieces off: over 1 piece, so it warns",
            {"movement": -744, "stock": 0, "pieces": 0, "warnings": ["recount_difference"]},
        ),
        move_case(
            "recount_two_pieces",
            "A recount 2 pieces off writes the adjustment and warns (R1.5)",
            "bun",
            12 * 62,
            {"kind": "recount", "counted": pcs(14)},
            "+124 g = +2 pieces > 1 piece",
            {"movement": 124, "warnings": ["recount_difference"]},
        ),
        move_case(
            "recount_grams_within_ten_percent",
            "A cheese recount in grams, 8% under the computed stock",
            "monterey",
            250,
            {"kind": "recount", "counted": g(230)},
            "-20 g against 10% of 250 = 25 g: no warning",
            {"movement": -20, "warnings": []},
        ),
        move_case(
            "recount_grams_over_ten_percent",
            "A cheese recount in grams, 20% under the computed stock",
            "monterey",
            250,
            {"kind": "recount", "counted": g(200)},
            "-50 g against 25 g: warns",
            {"movement": -50, "warnings": ["recount_difference"]},
        ),
        move_case(
            "s1_stock_out_for_someone_else",
            "S1 step 4: 2 eggs out of the pantry for someone else; no intake",
            "egg",
            1500,
            {"kind": "stock_out", "quantity": pcs(2), "reason": "other_use"},
            "2 x 60 g = -120 g",
            {"movement": -120, "stock": 1380, "pieces": 23},
        ),
        move_case(
            "s2_stock_out_all",
            "S2 step 5: the rib eye that cannot be bought again, all of it",
            "ribeye",
            450,
            {"kind": "stock_out", "all": True, "reason": "other_use"},
            "-450 g; stock 0",
            {"movement": -450, "stock": 0},
        ),
        move_case(
            "stock_out_all_with_nothing",
            "Taking out 'all' of nothing is refused",
            "ribeye",
            0,
            {"kind": "stock_out", "all": True, "reason": "waste"},
        ),
        move_case(
            "stock_out_below_zero",
            "Taking out more than the computed stock: written, with a warning (R2.7)",
            "monterey",
            50,
            {"kind": "stock_out", "quantity": g(80), "reason": "waste"},
            "50 - 80 = -30 g",
            {"stock": -30, "warnings": ["negative_stock"]},
        ),
        move_case(
            "eaten_leaves_some",
            "Eating takes what was eaten",
            "monterey",
            250,
            {"kind": "eaten", "taken": 200},
            "250 - 200 = 50 g",
            {"movement": -200, "stock": 50, "warnings": []},
        ),
        move_case(
            "eaten_a_little_over_the_package",
            "A package that held 5 g more than it printed is finished, not owed (R9.48)",
            "monterey",
            200,
            {"kind": "eaten", "taken": 205},
            "5 g over is 2.4% of 205, within 10%: the stock is 0",
            {"movement": -200, "stock": 0, "warnings": []},
        ),
        move_case(
            "eaten_well_over_the_stock",
            "A purchase was not logged: the stock goes below zero and says so",
            "monterey",
            100,
            {"kind": "eaten", "taken": 205},
            "105 g over is 51% of 205: 100 - 205 = -105 g",
            {"movement": -205, "stock": -105, "warnings": ["negative_stock"]},
        ),
        move_case(
            "eaten_with_nothing_on_hand",
            "Nothing was there to round: it stays owed",
            "monterey",
            0,
            {"kind": "eaten", "taken": 5},
            "0 - 5 = -5 g",
            {"movement": -5, "stock": -5, "warnings": ["negative_stock"]},
        ),
        list_case(
            "s2_shopping_list",
            "S2 step 6: the next three days' pending plan against the pantry",
            [
                {"product": k, "quantity": g(v)}
                for k, v in {"egg": 720, "linseed_bread": 210, "monterey": 90, "bun": 372}.items()
            ],
            {"egg": 300, "linseed_bread": 400, "monterey": 60, "bun": 13 * 62},
            "Egg 720 - 300 = 420 g -> 1 package of 1800 g; cheese 90 - 60 = 30 g -> 1 of 400 g; "
            "bread and buns have enough and are left out",
        ),
        list_case(
            "shopping_list_negative_stock_and_no_package",
            "Negative stock counts as none; a product without a package size gets no package count",
            [{"product": "ribeye", "quantity": g(300)}, {"product": "egg", "quantity": pcs(3)}],
            {"ribeye": 0, "egg": -60},
            "Rib eye short 300 g, no package size; eggs 180 g needed, -60 on hand counts as 0",
        ),
    ]
    return suite(
        "stock",
        "Stock from movements: purchases, recounts and stock-outs with the stock they leave and "
        "their warnings, and the shopping list.",
        ["R1.3", "R1.4", "R1.5", "R2.7", "R3.14", "R3.15"],
        cases,
    )


# --- diet_day.json --------------------------------------------------------------------------------


def moment_case(cid, description, moment, zone, cutoff, day):
    got = ref.diet_day(datetime.fromisoformat(moment), zone, time.fromisoformat(cutoff)).isoformat()
    assert got == day, f"{cid}: {got}, derived {day}"
    i = {"moment": moment, "time_zone": zone, "cutoff": cutoff}
    return case(cid, description, i, {"day": day})


def diet_day() -> dict:
    mx, ny = "America/Mexico_City", "America/New_York"
    cases = [
        moment_case(
            "afternoon",
            "A moment in UTC, read on the local clock",
            "2030-03-13T20:15:00+00:00",
            mx,
            "04:00",
            "2030-03-13",
        ),
        moment_case(
            "after_midnight",
            "00:40 still belongs to the day before",
            "2030-03-14T06:40:00+00:00",
            mx,
            "04:00",
            "2030-03-13",
        ),
        moment_case(
            "last_second",
            "03:59:59 is the last second of the day before",
            "2030-03-14T09:59:59+00:00",
            mx,
            "04:00",
            "2030-03-13",
        ),
        moment_case(
            "cutoff",
            "The cutoff itself starts the new day",
            "2030-03-14T10:00:00+00:00",
            mx,
            "04:00",
            "2030-03-14",
        ),
        moment_case(
            "utc_date_ahead",
            "Evening here, the next date in UTC",
            "2030-03-14T03:00:00+00:00",
            mx,
            "04:00",
            "2030-03-13",
        ),
        moment_case(
            "other_offset",
            "The offset the moment came with does not matter",
            "2030-03-14T11:30:00+02:00",
            mx,
            "04:00",
            "2030-03-13",
        ),
        moment_case(
            "clock_forward",
            "The night the clock skips an hour, 03:30 is 2.5 hours after midnight",
            "2030-03-10T07:30:00+00:00",
            ny,
            "04:00",
            "2030-03-09",
        ),
        moment_case(
            "clock_back",
            "The night an hour repeats, 04:10 is past the cutoff",
            "2030-11-03T09:10:00+00:00",
            ny,
            "04:00",
            "2030-11-03",
        ),
        moment_case(
            "midnight_cutoff",
            "A cutoff at midnight is the calendar day",
            "2030-03-14T06:00:00+00:00",
            mx,
            "00:00",
            "2030-03-14",
        ),
    ]
    return suite(
        "diet_day",
        "The diet day a moment belongs to: the local date, starting at the cutoff.",
        ["I11", "R1.10"],
        cases,
    )


# --- period_summary.json --------------------------------------------------------------------------


def period_case(cid, description, days, derivation, expect):
    got = ref.period_summary(days)
    for nutrient, fields in expect.items():
        for k, want in fields.items():
            have = got[nutrient][k]
            assert have == want or close(have, want), f"{cid}: {nutrient}.{k} is {have}"
    return case(cid, description, {"days": days}, got, derivation)


def period_summary() -> dict:
    def d(kcal, protein, target_kcal=2000, target_protein=120):
        return {
            "kcal": kcal,
            "protein_g": protein,
            "target_kcal": target_kcal,
            "target_protein_g": target_protein,
        }

    nothing = {"mean": None, "target": None, "difference": None, "n": 0}
    cases = [
        period_case(
            "two_types",
            "Each day against its own target",
            [d(1900, 110), d(2300, 130, 2200)],
            "(1900 + 2300) / 2 = 2100 against 2100; 120 against 120",
            {
                "kcal": {"mean": 2100, "target": 2100, "difference": 0, "n": 2},
                "protein_g": {"mean": 120, "difference": 0},
            },
        ),
        period_case(
            "unknown_days_left_out",
            "A day with no total, or no target, takes neither side",
            [d(1800, None), d(None, None), d(2100, 100, None, None)],
            "only the first day has both, and only for energy",
            {"kcal": {"mean": 1800, "difference": -200, "n": 1}, "protein_g": nothing},
        ),
        period_case(
            "no_days",
            "No days, no mean",
            [],
            "nothing to average",
            {"kcal": nothing, "protein_g": nothing},
        ),
    ]
    return suite(
        "period_summary",
        "The mean of a run of days against the mean of their targets. The phone's; the server has no use for it yet.",
        ["R9.8"],
        cases,
    )


# --- main -----------------------------------------------------------------------------------------

SUITES = {
    "catalog": catalog,
    "unit_conversion": unit_conversion,
    "measured_pieces": measured_pieces,
    "day_total": day_total,
    "weight_trend": weight_trend,
    "weight_average": weight_average,
    "expenditure": expenditure,
    "targets": targets,
    "solver": solver,
    "plan_cut": plan_cut,
    "body_progress": body_progress,
    "label_check": label_check,
    "stock": stock,
    "diet_day": diet_day,
    "period_summary": period_summary,
} | generate_training.SUITES


def render(data: dict) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n"


def main() -> int:
    check = "--check" in sys.argv[1:]
    stale = []
    for name, build in SUITES.items():
        path = HERE / f"{name}.json"
        text = render(build())
        if check:
            if not path.exists() or path.read_text() != text:
                stale.append(path.name)
        else:
            path.write_text(text)
    if stale:
        print("stale vectors, run generate.py:", ", ".join(stale))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
