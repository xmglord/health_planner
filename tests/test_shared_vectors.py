"""The Python implementation against the shared test vectors (requirements R3.1).

Each suite of test_vectors/ that the domain implements is listed here; a suite joins this file
with the slice that implements its rules.
"""

import json
import math
from dataclasses import asdict
from datetime import date, datetime, time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from health_planner.domain import stock as stock_rules
from health_planner.domain import targets as target_rules
from health_planner.domain.days import diet_day
from health_planner.domain.errors import DomainError
from health_planner.domain.label_check import label_check
from health_planner.domain.solver import SolveItem, solve_meal
from health_planner.domain.totals import FreeItem, Item, Product, ProductItem, Target, day_total
from health_planner.domain.units import (
    ProductConversions,
    Quantity,
    convert,
    convert_measured_pieces,
)

VECTORS = Path(__file__).resolve().parent.parent / "test_vectors"


def load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((VECTORS / f"{name}.json").read_text())
    return data


CATALOG = load("catalog")["products"]


def product(key: str) -> Product:
    p = CATALOG[key]
    conversions = ProductConversions(
        unit=p["unit"],
        basis_quantity=p["basis_quantity"],
        basis_unit=p["basis_unit"],
        basis_state=p["basis_state"],
        piece_weight_g=p["piece_weight_g"],
        density_g_per_ml=p["density_g_per_ml"],
        yield_ratio=p["yield_ratio"],
        package_quantity=p["package_quantity"],
    )
    return Product(conversions, dict(p["nutrients"]))


def quantity(q: dict[str, Any]) -> Quantity:
    return Quantity(q["value"], q["unit"], q["state"])


def assert_matches(got: Any, expected: Any, tolerance: float, path: str = "") -> None:
    """Equal within the suite's tolerance; lists in order; None only matches None (R3.1)."""
    if isinstance(expected, dict):
        assert isinstance(got, dict), path
        assert set(got) == set(expected), f"{path}: keys {sorted(got)} != {sorted(expected)}"
        for k in expected:
            assert_matches(got[k], expected[k], tolerance, f"{path}.{k}")
    elif isinstance(expected, list):
        assert isinstance(got, list), path
        assert len(got) == len(expected), path
        for i, (g, e) in enumerate(zip(got, expected, strict=True)):
            assert_matches(g, e, tolerance, f"{path}[{i}]")
    elif isinstance(expected, bool) or expected is None or isinstance(expected, str):
        assert got == expected, f"{path}: {got!r} != {expected!r}"
    else:
        assert isinstance(got, int | float), f"{path}: {got!r} is not a number"
        assert math.isclose(got, expected, rel_tol=0, abs_tol=tolerance), (
            f"{path}: {got} != {expected}"
        )


def cases(suite: str) -> list[Any]:
    data = load(suite)
    return [pytest.param(c, data["tolerance"]["abs"], id=c["id"]) for c in data["cases"]]


@pytest.mark.parametrize(("case", "tolerance"), cases("unit_conversion"))
def test_unit_conversion(case: dict[str, Any], tolerance: float) -> None:
    try:
        c = convert(
            product(case["input"]["product"]).conversions, quantity(case["input"]["quantity"])
        )
        got: dict[str, Any] = {
            "basis_quantity": c.basis_quantity,
            "mass_g": c.mass_g,
            "stock_quantity": c.stock_quantity,
            "stock_pieces": c.stock_pieces,
            "assumptions": list(c.assumptions),
        }
    except DomainError as e:
        got = {"error": e.code}
    assert_matches(got, case["expected"], tolerance)


@pytest.mark.parametrize(("case", "tolerance"), cases("measured_pieces"))
def test_measured_pieces(case: dict[str, Any], tolerance: float) -> None:
    i = case["input"]
    try:
        c = convert_measured_pieces(
            product(i["product"]).conversions, quantity(i["quantity"]), i["pieces"]
        )
        got: dict[str, Any] = {
            "basis_quantity": c.basis_quantity,
            "mass_g": c.mass_g,
            "stock_quantity": c.stock_quantity,
            "stock_pieces": c.stock_pieces,
            "assumptions": list(c.assumptions),
        }
    except DomainError as e:
        got = {"error": e.code}
    assert_matches(got, case["expected"], tolerance)


def item(entry: dict[str, Any]) -> Item:
    if "product" in entry:
        return ProductItem(
            product(entry["product"]), quantity(entry["quantity"]), entry["provenance"]
        )
    return FreeItem(quantity(entry["quantity"]), entry["provenance"], dict(entry["nutrients"]))


@pytest.mark.parametrize(("case", "tolerance"), cases("day_total"))
def test_day_total(case: dict[str, Any], tolerance: float) -> None:
    t = case["input"]["target"]
    try:
        r = day_total(
            [item(e) for e in case["input"]["entries"]],
            Target(t["kcal"], t["protein_g"], t["protein_g_max"]),
        )
        got: dict[str, Any] = {
            "totals": {
                n: {"value": v.value, "coverage_pct": v.coverage_pct} for n, v in r.totals.items()
            },
            "energy_split": {
                "measured": r.energy_measured_kcal,
                "estimated": r.energy_estimated_kcal,
            },
            "remaining": {
                "kcal": r.remaining_kcal,
                "protein_g": r.remaining_protein_g,
                "protein_g_to_max": r.remaining_protein_g_to_max,
            },
            "assumptions": [{"code": code, "entry": index} for code, index in r.assumptions],
        }
    except DomainError as e:
        got = {"error": e.code}
    assert_matches(got, case["expected"], tolerance)


@pytest.mark.parametrize(("case", "tolerance"), cases("solver"))
def test_solver(case: dict[str, Any], tolerance: float) -> None:
    i = case["input"]
    solve = [
        SolveItem(
            product(s["product"]),
            s["quantity"]["value"],
            s["quantity"]["unit"],
            i["bounds"].get(s["product"], {}).get("min"),
            i["bounds"].get(s["product"], {}).get("max"),
        )
        for s in i["solve"]
    ]
    r = solve_meal([item(e) for e in i["fixed"]], solve, i["goal"])
    if r.items is None:
        got: dict[str, Any] = {"no_solution": r.no_solution}
    else:
        got = {
            "items": [
                {"product": s["product"], "unit": s["quantity"]["unit"], "exact": x.exact,
                 "rounded": x.rounded}
                for s, x in zip(i["solve"], r.items, strict=True)
            ],
            "residual": r.residual,
        }  # fmt: skip
    assert_matches(got, case["expected"], tolerance)


def q_or_none(q: dict[str, Any] | None) -> Quantity | None:
    return None if q is None else Quantity(q["value"], q["unit"], q.get("state"))


@pytest.mark.parametrize(("case", "tolerance"), cases("stock"))
def test_stock(case: dict[str, Any], tolerance: float) -> None:
    i = case["input"]
    try:
        if "move" in i:
            m = i["move"]
            p = product(m["product"]).conversions
            op = m["op"]
            if op["kind"] == "eaten":
                move = stock_rules.eaten(p, m["on_hand"], op["taken"])
            elif op["kind"] == "purchase":
                move = stock_rules.purchase(
                    p, m["on_hand"], quantity(op["quantity"]), q_or_none(op.get("stated_total"))
                )
            elif op["kind"] == "recount":
                move = stock_rules.recount(p, m["on_hand"], quantity(op["counted"]))
            else:
                q = None if op.get("all") else quantity(op["quantity"])
                move = stock_rules.stock_out(p, m["on_hand"], q)
            got: dict[str, Any] = {
                "movement": move.movement,
                "stock": move.after.stock,
                "pieces": move.after.pieces,
                "packages": move.after.packages,
                "warnings": list(move.warnings),
            }
        else:
            sl = i["shopping_list"]
            needed: dict[int | str, float] = {}
            for line in sl["planned"]:
                key = line["product"]
                needed[key] = needed.get(key, 0.0) + stock_rules.as_stock(
                    product(key).conversions, quantity(line["quantity"])
                )
            rows = stock_rules.shopping_list(
                needed,
                dict(sl["on_hand"]),
                {k: product(str(k)).conversions.package_quantity for k in needed},
            )
            got = {
                "rows": [
                    {"product": r.key, "planned": r.planned, "on_hand": r.on_hand,
                     "short": r.short, "packages_to_buy": r.packages_to_buy}
                    for r in rows
                ]
            }  # fmt: skip
    except DomainError as e:
        got = {"error": e.code}
    assert_matches(got, case["expected"], tolerance)


@pytest.mark.parametrize(("case", "tolerance"), cases("weight_trend"))
def test_weight_trend(case: dict[str, Any], tolerance: float) -> None:
    got = {"trend": target_rules.weight_trend(case["input"]["weights_kg"])}
    assert_matches(got, case["expected"], tolerance)


@pytest.mark.parametrize(("case", "tolerance"), cases("weight_average"))
def test_weight_average(case: dict[str, Any], tolerance: float) -> None:
    values, window = case["input"]["values"], case["input"]["window_days"]
    got: dict[str, Any] = {}
    try:
        got["moving_average"] = [
            {"mean": m.mean, "n": m.n} for m in target_rules.moving_average(values, window)
        ]
    except DomainError as e:
        got["moving_average"] = {"error": e.code}
    try:
        c = target_rules.window_change(values, window)
        got["window_change"] = {
            "current": {"mean": c.current.mean, "n": c.current.n},
            "previous": {"mean": c.previous.mean, "n": c.previous.n},
            "difference": c.difference,
            "per_week": c.per_week,
        }
    except DomainError as e:
        got["window_change"] = {"error": e.code}
    assert_matches(got, case["expected"], tolerance)


@pytest.mark.parametrize(("case", "tolerance"), cases("expenditure"))
def test_expenditure(case: dict[str, Any], tolerance: float) -> None:
    i = case["input"]
    profile = dict(i["profile"]) | {"birth_date": date.fromisoformat(i["profile"]["birth_date"])}
    days = [d | {"day": date.fromisoformat(d["day"])} for d in i["days"]]
    try:
        got = target_rules.expenditure(days, date.fromisoformat(i["as_of"]), profile)
    except DomainError as e:
        got = {"error": e.code}
    assert_matches(got, case["expected"], tolerance)


@pytest.mark.parametrize(("case", "tolerance"), cases("targets"))
def test_targets(case: dict[str, Any], tolerance: float) -> None:
    i = case["input"]
    as_of = date.fromisoformat(i["as_of"])
    try:
        if i["operation"] == "propose":
            got = target_rules.propose_targets(
                i["expenditure_kcal"], i["trend_weight_kg"], i["settings"], as_of, i["previous"]
            )
        else:
            got = target_rules.respread_targets(i["previous"], i["settings"], as_of)
    except DomainError as e:
        got = {"error": e.code}
    assert_matches(got, case["expected"], tolerance)


@pytest.mark.parametrize(("case", "tolerance"), cases("diet_day"))
def test_diet_day(case: dict[str, Any], tolerance: float) -> None:
    i = case["input"]
    day = diet_day(
        datetime.fromisoformat(i["moment"]),
        ZoneInfo(i["time_zone"]),
        time.fromisoformat(i["cutoff"]),
    )
    assert_matches({"day": day.isoformat()}, case["expected"], tolerance)


@pytest.mark.parametrize(("case", "tolerance"), cases("label_check"))
def test_label_check(case: dict[str, Any], tolerance: float) -> None:
    given = case["input"]
    assert_matches(
        asdict(label_check(given["basis_g"], given["figures"])), case["expected"], tolerance
    )
