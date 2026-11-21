"""Slice 3 through an MCP client: templates, the plan, the solver and confirmation, walked along
scenario S1 (requirements §1, §2.3, §2.4). Body, stock-out and closing steps belong to later
slices and are skipped here."""

from datetime import date
from typing import Any

import pytest
import sqlalchemy as sa

from health_planner.db import schema as t
from tests.test_get_day import DAY, seed_catalog, seed_rest_target, vector
from tests.test_logging import count, ok, refused, stock
from tests.test_shared_vectors import assert_matches

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def ids(engine: sa.Engine) -> dict[str, int]:
    with engine.begin() as conn:
        catalog = seed_catalog(conn)
        seed_rest_target(conn, date(2026, 11, 1))
    return catalog


def line(meal: str, product_id: int, value: float, unit: str = "g") -> dict[str, Any]:
    return {"meal": meal, "product_id": product_id, "quantity": {"value": value, "unit": unit}}


def rest_menu(ids: dict[str, int]) -> list[dict[str, Any]]:
    """The S1 plan: the breakfast of reference.S1_PLANNED_BREAKFAST, lunch and the shake."""
    return [
        line("breakfast", ids["egg"], 240),
        line("breakfast", ids["boneless"], 100),
        line("breakfast", ids["linseed_bread"], 70),
        line("lunch", ids["burger"], 240),
        line("lunch", ids["monterey"], 30),
        line("lunch", ids["bun"], 2, "piece"),
        line("dinner", ids["shake"], 1, "piece"),
    ]


async def plan_s1_day(engine: sa.Engine, ids: dict[str, int]) -> dict[str, Any]:
    await ok(engine, "save_plan_template", day_type="rest", items=rest_menu(ids), key="tmpl-rest")
    return await ok(
        engine, "save_plan", day=DAY.isoformat(), planned_type="rest", key="plan-s1-key"
    )


async def test_a_day_is_filled_from_its_template(engine: sa.Engine, ids: dict[str, int]) -> None:
    template = await ok(
        engine, "save_plan_template", day_type="rest", items=rest_menu(ids), key="tmpl-rest"
    )
    assert len(template["items"]) == 7
    assert template["target"]["kcal"] == 2000
    data = await ok(
        engine, "save_plan", day=DAY.isoformat(), planned_type="rest", key="plan-s1-key"
    )
    assert len(data["plan"]) == 7
    assert all(p["status"] == "pending" for p in data["plan"])
    assert data["projected"]["day_type"]["planned"] == "rest"
    # Projected = the whole plan eaten; nothing logged yet.
    assert data["projected"]["totals"]["kcal"]["value"] > 0
    day = await ok(engine, "get_day", day=DAY.isoformat())
    assert day["totals"]["kcal"]["value"] == 0
    assert len(day["unconfirmed_plan"]) == 7  # R1.12


async def test_s1_step_2_the_solver_returns_the_quantity(
    engine: sa.Engine, ids: dict[str, int]
) -> None:
    await plan_s1_day(engine, ids)
    eggs = {"product_id": ids["egg"], "quantity": {"value": 4, "unit": "piece"}}
    boneless = {"product_id": ids["boneless"], "quantity": {"value": 100, "unit": "g"}}
    data = await ok(
        engine,
        "propose_plan",
        day=DAY.isoformat(),
        meal="breakfast",
        alternatives=[
            {"label": "4 eggs fixed", "items": [eggs, boneless]},
        ],
        solve={"items": [ids["boneless"]], "goal": "energy"},
    )
    solved = data["alternatives"][0]
    case = vector("solver", "s1_eggs_fixed_energy")["expected"]
    assert solved["solution"]["items"][0]["rounded"] == case["items"][0]["rounded"] == 179
    assert solved["solution"]["residual"]["kcal"] == pytest.approx(case["residual"]["kcal"])
    assert solved["meal_totals"]["kcal"] == pytest.approx(754.9)
    assert solved["meal_totals"]["protein_g"] == pytest.approx(57.09)
    # Solving both for energy and protein instead: 2 eggs and 258 g.
    both = await ok(
        engine,
        "propose_plan",
        day=DAY.isoformat(),
        meal="breakfast",
        alternatives=[{"label": "both solved", "items": [eggs, boneless]}],
        solve={"items": [ids["egg"], ids["boneless"]], "goal": "energy_and_protein"},
    )
    rounded = [i["rounded"] for i in both["alternatives"][0]["solution"]["items"]]
    assert rounded == [2, 258]
    assert count(engine, t.intake_entry) == 0  # propose_plan writes nothing


async def test_s1_confirmations_reach_the_scenario_total(
    engine: sa.Engine, ids: dict[str, int]
) -> None:
    await plan_s1_day(engine, ids)
    # Step 3: "4 eggs 242 g, boneless 106 g", the bread line dropped.
    breakfast = await ok(
        engine, "confirm_planned", day=DAY.isoformat(), meal="breakfast", key="conf-breakfast",
        adjustments=[
            {"product_id": ids["egg"], "quantity": {"value": 242, "unit": "g"}},
            {"product_id": ids["boneless"], "quantity": {"value": 106, "unit": "g"}},
            {"product_id": ids["linseed_bread"], "removed": True},
        ],
    )  # fmt: skip
    assert [e["provenance"] for e in breakfast["entries"]] == ["weighed", "weighed"]
    assert all(e["plan_item_id"] is not None for e in breakfast["entries"])
    assert stock(engine, ids["egg"]) == pytest.approx(-242)
    # Step 5: lunch weights.
    await ok(
        engine, "confirm_planned", day=DAY.isoformat(), meal="lunch", key="conf-lunch",
        adjustments=[
            {"product_id": ids["burger"], "quantity": {"value": 238, "unit": "g"}},
            {"product_id": ids["monterey"], "quantity": {"value": 31, "unit": "g"}},
            {"product_id": ids["bun"], "quantity": {"value": 125, "unit": "g"}},
        ],
    )  # fmt: skip
    # Step 6: "only the shake for dinner" - planned in pieces, so no weight is needed (R2.10).
    dinner = await ok(
        engine, "confirm_planned", day=DAY.isoformat(), meal="dinner", key="conf-dinner"
    )
    assert [e["provenance"] for e in dinner["entries"]] == ["label_portion"]

    expected = vector("day_total", "s1_day")["expected"]
    state = dinner["state"]
    assert_matches(state["totals"], expected["totals"], 1e-6)
    assert_matches(state["remaining"], expected["remaining"], 1e-6)
    assert state["totals"]["kcal"]["value"] == pytest.approx(1666.8, abs=0.05)  # S1 shows 1 decimal
    assert state["unconfirmed_plan"] == []  # the bread was removed, everything else confirmed


async def test_a_corrected_confirmation_stays_confirmed(
    engine: sa.Engine, ids: dict[str, int]
) -> None:
    """2026-11-12: part of the confirmed milk went to the cat, so the entry is corrected; and
    2026-11-17: the shake confirmed the night before was never taken, so it is removed. Neither
    may leave its plan line pending, or the close lists it and a model may log it again."""
    await plan_s1_day(engine, ids)
    dinner = await ok(engine, "confirm_planned", day=DAY.isoformat(), meal="dinner",
                      key="conf-dinner")  # fmt: skip
    lunch = await ok(
        engine, "confirm_planned", day=DAY.isoformat(), meal="lunch", key="conf-lunch",
        adjustments=[
            {"product_id": ids["burger"], "quantity": {"value": 238, "unit": "g"}},
            {"product_id": ids["monterey"], "quantity": {"value": 31, "unit": "g"}},
            {"product_id": ids["bun"], "quantity": {"value": 125, "unit": "g"}},
        ],
    )  # fmt: skip
    burger = next(e for e in lunch["entries"] if e["product_id"] == ids["burger"])
    fixed = await ok(engine, "correct_entry", entry_id=burger["id"], key="fix-burger",
                     replacement={"product_id": ids["burger"], "provenance": "weighed",
                                  "quantity": {"value": 200, "unit": "g"}})  # fmt: skip
    assert fixed["new_entry"]["plan_item_id"] == burger["plan_item_id"]
    removed = await ok(engine, "correct_entry", entry_id=dinner["entries"][0]["id"], remove=True,
                       key="drop-shake")  # fmt: skip
    pending = {line["meal"] for line in removed["state"]["unconfirmed_plan"]}
    assert pending == {"breakfast"}  # only what was never confirmed


async def test_a_weighed_line_is_not_confirmed_without_its_weight(
    engine: sa.Engine, ids: dict[str, int]
) -> None:
    await plan_s1_day(engine, ids)
    code = await refused(
        engine, "confirm_planned", day=DAY.isoformat(), meal="breakfast", key="no-weights"
    )
    assert code == "quantity_required"
    assert count(engine, t.intake_entry) == 0


async def test_replacing_a_plan_keeps_confirmed_lines(
    engine: sa.Engine, ids: dict[str, int]
) -> None:
    await plan_s1_day(engine, ids)
    await ok(engine, "confirm_planned", day=DAY.isoformat(), meal="dinner", key="conf-dinner")
    data = await ok(
        engine, "save_plan", day=DAY.isoformat(), key="replan-1",
        items=[line("breakfast", ids["yogurt"], 200)],
    )  # fmt: skip
    statuses = sorted((p["meal"], p["status"]) for p in data["plan"])
    assert statuses == [("breakfast", "pending"), ("dinner", "confirmed")]


async def test_alternatives_compare_price_and_stock(engine: sa.Engine, ids: dict[str, int]) -> None:
    def dish(name: str, kcal: float, price: float) -> dict[str, Any]:
        return {
            "name": name, "quantity": {"value": 400, "unit": "g"}, "nutrients": {"kcal": kcal},
            "provenance": "estimated_description", "confidence": 0.7, "price": price,
        }  # fmt: skip

    data = await ok(
        engine, "propose_plan", day=DAY.isoformat(), meal="dinner",
        alternatives=[
            {"label": "tacos", "items": [dish("Tacos", 700, 180)]},
            {"label": "burger", "items": [dish("Burger", 950, 240)]},
            {"label": "at home", "items": [line("dinner", ids["egg"], 180) | {"meal": None}]},
        ],
    )  # fmt: skip
    by_label = {a["label"]: a for a in data["alternatives"]}
    assert by_label["tacos"]["price_vs_cheapest"] == 0
    assert by_label["burger"]["price_vs_cheapest"] == 60
    assert by_label["at home"]["price"] is None  # groceries carry no price (R1.6)
    short = by_label["at home"]["stock_short"]
    assert [s["product_id"] for s in short] == [ids["egg"]]  # nothing was bought
    assert short[0]["short"] == pytest.approx(180)
