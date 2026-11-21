"""The five daily-loop scenarios of requirements §1, end to end through an MCP client (D1).

Each test walks its scenario's steps with the tools the table names, as the connector would,
and checks the day against the `day_total` vector of the same scenario: totals with coverage,
measured against estimated energy, and what remains. Quantities come from reference.py.
"""

from datetime import date, datetime
from typing import Any

import pytest
import sqlalchemy as sa
from mcp import Client

from health_planner.db import schema as t
from health_planner.server import build_server
from tests.test_get_day import DAY, SETTINGS, TZ, insert, seed_catalog, vector
from tests.test_logging import ok, stock
from tests.test_shared_vectors import assert_matches

pytestmark = pytest.mark.anyio

TARGETS = {  # reference.TARGETS
    "rest": (2000, 170, 200),
    "strength": (2450, 170, 200),
    "cardio": (2350, 170, 200),
}


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def ids(engine: sa.Engine) -> dict[str, int]:
    with engine.begin() as conn:
        catalog = seed_catalog(conn)
        set_id = insert(
            conn,
            sa.insert(t.target_set).values(effective_from=date(2026, 11, 1), method="imported"),
        )
        for day_type, (kcal, protein, protein_max) in TARGETS.items():
            conn.execute(
                sa.insert(t.target_by_day_type).values(
                    target_set_id=set_id, day_type=day_type, kcal=kcal, protein_g=protein,
                    protein_g_max=protein_max, fat_g_min=50,
                )
            )  # fmt: skip
    return catalog


def q(value: float, unit: str = "g", state: str | None = None) -> dict[str, Any]:
    return {"value": value, "unit": unit} | ({"state": state} if state else {})


def product(
    pid: int, quantity: dict[str, Any], provenance: str = "weighed", **extra: Any
) -> dict[str, Any]:
    return {"product_id": pid, "quantity": quantity, "provenance": provenance} | extra


def free(
    name: str, quantity: dict[str, Any], nutrients: dict[str, float], provenance: str, **extra: Any
) -> dict[str, Any]:
    return {"name": name, "quantity": quantity, "nutrients": nutrients,
            "provenance": provenance, "confidence": 0.8} | extra  # fmt: skip


def line(meal: str, pid: int, quantity: dict[str, Any]) -> dict[str, Any]:
    return {"meal": meal, "product_id": pid, "quantity": quantity}


def adjust(pid: int, grams: float) -> dict[str, Any]:
    return {"product_id": pid, "quantity": q(grams)}


async def at(engine: sa.Engine, when: datetime, tool: str, **arguments: Any) -> dict[str, Any]:
    """Call a tool with the server's clock at `when`, for steps whose time matters."""
    server = build_server(SETTINGS, engine, now=lambda: when)
    async with Client(server) as client:
        result = await client.call_tool(tool, arguments)
    assert not result.is_error, result.content
    assert result.structured_content is not None
    data: dict[str, Any] = result.structured_content
    return data


def check_day(state: dict[str, Any], case_id: str) -> None:
    expected = vector("day_total", case_id)["expected"]
    assert_matches(state["totals"], expected["totals"], 1e-6)
    assert_matches(state["energy_split"], expected["energy_split"], 1e-6)
    assert_matches(state["remaining"], expected["remaining"], 1e-6)


D = DAY.isoformat()


async def test_s1_rest_day_at_home(engine: sa.Engine, ids: dict[str, int]) -> None:
    await ok(engine, "record_purchase", product_id=ids["egg"], quantity=q(1800), key="s1-eggs-in")
    # 1. Morning weight: stored, and it counts.
    weighed = await ok(engine, "log_body_measurement", weight_kg=80.6, fat_pct=19.5,
                       measured_at=datetime(2026, 11, 16, 7, tzinfo=TZ).isoformat(),
                       key="s1-weigh-in")  # fmt: skip
    assert weighed["measurement"]["counts_for_day"] is True
    await ok(engine, "save_plan", day=D, planned_type="rest", key="s1-the-plan", items=[
        line("breakfast", ids["egg"], q(240)), line("breakfast", ids["boneless"], q(100)),
        line("breakfast", ids["linseed_bread"], q(70)), line("lunch", ids["burger"], q(240)),
        line("lunch", ids["monterey"], q(30)), line("lunch", ids["bun"], q(2, "piece")),
        line("dinner", ids["shake"], q(1, "piece")),
    ])  # fmt: skip
    # 2. Drop the bread, 4 eggs fixed: the tool returns the boneless.
    proposal = await ok(engine, "propose_plan", day=D, meal="breakfast",
                        alternatives=[{"label": "no bread", "items": [
                            {"product_id": ids["egg"], "quantity": q(4, "piece")},
                            {"product_id": ids["boneless"], "quantity": q(100)}]}],
                        solve={"items": [ids["boneless"]], "goal": "energy"})  # fmt: skip
    assert proposal["alternatives"][0]["solution"]["items"][0]["rounded"] == 179
    # 3. "4 eggs 242 g, boneless 106 g", the bread line dropped.
    await ok(engine, "confirm_planned", day=D, meal="breakfast", key="s1-breakfast",
             adjustments=[adjust(ids["egg"], 242), adjust(ids["boneless"], 106),
                          {"product_id": ids["linseed_bread"], "removed": True}])  # fmt: skip
    # 4. Two more eggs out of the pantry for someone else: a movement, no intake.
    await ok(engine, "record_stock_out", product_id=ids["egg"], quantity=q(2, "piece"),
             reason="other_use", key="s1-eggs-out")  # fmt: skip
    # 5. Lunch weights.
    await ok(engine, "confirm_planned", day=D, meal="lunch", key="s1-the-lunch",
             adjustments=[adjust(ids["burger"], 238), adjust(ids["monterey"], 31),
                          adjust(ids["bun"], 125)])  # fmt: skip
    # 6. Only the shake for dinner; rest day; close it.
    await ok(engine, "confirm_planned", day=D, meal="dinner", key="s1-dinner-1")
    closed = await ok(engine, "update_day", day=D, actual_type="rest", close=True,
                      key="s1-close-day")  # fmt: skip
    check_day(closed["state"], "s1_day")
    assert closed["state"]["unconfirmed_plan"] == []
    assert 1800 - stock(engine, ids["egg"]) == pytest.approx(362)  # 6.03 pieces
    # 7. At 00:40 after closing, a yogurt: before the cutoff, so it lands on the closed day.
    late = await at(engine, datetime(2026, 11, 17, 0, 40, tzinfo=TZ), "log_intake",
                    meal="snack", key="s1-late-yog",
                    items=[product(ids["yogurt"], q(125))])  # fmt: skip
    assert late["state"]["day"] == D
    assert "day_closed" in [w["code"] for w in late["warnings"]]


async def test_s2_shopping_day(engine: sa.Engine, ids: dict[str, int]) -> None:
    for key, grams in {"ribeye": 450, "bun": 4 * 62}.items():
        await ok(engine, "record_purchase", product_id=ids[key], quantity=q(grams),
                 key=f"s2-open-{key}")  # fmt: skip
    with engine.begin() as conn:  # the donut is looked up, not yet confirmed (I6)
        conn.execute(
            sa.update(t.product).where(t.product.c.id == ids["donut"]).values(status="proposed")
        )
    await ok(engine, "save_plan", day=D, planned_type="strength", key="s2-the-plan", items=[
        line("breakfast", ids["egg"], q(240)), line("breakfast", ids["bacon"], q(100)),
        line("breakfast", ids["linseed_bread"], q(50)),
        line("breakfast", ids["milk"], q(1, "package")),
        line("lunch", ids["tuna"], q(200)), line("lunch", ids["monterey"], q(30)),
        line("lunch", ids["linseed_bread"], q(60)),
        line("dinner", ids["yogurt"], q(250)), line("dinner", ids["shake"], q(1, "piece")),
    ])  # fmt: skip
    # 1. Breakfast weights, "milk confirmed": one 1 L package, no weight.
    breakfast = await ok(engine, "confirm_planned", day=D, meal="breakfast", key="s2-breakfast",
                         adjustments=[adjust(ids["egg"], 237), adjust(ids["bacon"], 97),
                                      adjust(ids["linseed_bread"], 50)])  # fmt: skip
    milk = [e for e in breakfast["entries"] if e["product_id"] == ids["milk"]]
    assert milk[0]["provenance"] == "label_portion"
    # 2. Swap the bread for the looked-up donut, once confirmed.
    await ok(engine, "confirm_product", product_id=ids["donut"], key="s2-donut-ok")
    await ok(engine, "save_plan", day=D, meal="lunch", key="s2-new-lunch", items=[
        line("lunch", ids["tuna"], q(200)), line("lunch", ids["monterey"], q(30)),
        line("lunch", ids["donut"], q(1, "piece")),
    ])  # fmt: skip
    await ok(engine, "confirm_planned", day=D, meal="lunch", key="s2-the-lunch",
             adjustments=[adjust(ids["tuna"], 201), adjust(ids["monterey"], 32)])  # fmt: skip
    # 3. Gum, weighed; melon cubes, estimated quantities of a product.
    await ok(engine, "log_intake", meal="snack", key="s2-gum-melon", items=[
        product(ids["gum"], q(4.5)),
        product(ids["melon"], q(20), "estimated_description", confidence=0.8),
    ])  # fmt: skip
    melon = product(ids["melon"], q(20), "estimated_description", confidence=0.8)
    await ok(engine, "log_intake", meal="snack", key="s2-2-more-cubes", items=[melon])
    # 4. A teaspoon of lemon pie: a free item, the rest unknown.
    await ok(engine, "log_intake", meal="snack", key="s2-lemon-pie", items=[
        free("Lemon pie, a teaspoon", q(10), {"kcal": 35}, "estimated_description"),
    ])  # fmt: skip
    # 5. The rib eye cannot be bought again: all of it out, then marked one_off.
    await ok(engine, "record_stock_out", product_id=ids["ribeye"], all=True, reason="other_use",
             key="s2-ribeye-out")  # fmt: skip
    assert stock(engine, ids["ribeye"]) == 0
    # 8. Recount at night: 8 new buns and 5 from before.
    await ok(engine, "record_purchase", product_id=ids["bun"], quantity=q(8, "piece"),
             key="s2-buns-in")  # fmt: skip
    recount = await ok(engine, "recount", product_id=ids["bun"], counted=q(13, "piece"),
                       key="s2-bun-count")  # fmt: skip
    assert recount["quantity"] == pytest.approx(62)
    assert recount["warnings"] == []
    # 9. Dinner; 10. close as strength.
    await ok(engine, "confirm_planned", day=D, meal="dinner", key="s2-the-dinner",
             adjustments=[adjust(ids["yogurt"], 252)])  # fmt: skip
    closed = await ok(engine, "update_day", day=D, actual_type="strength", close=True,
                      key="s2-close-day")  # fmt: skip
    check_day(closed["state"], "s2_day")


async def test_s3_eating_out(engine: sa.Engine, ids: dict[str, int]) -> None:
    # 1. Two weigh-ins; the user picks the second.
    first = await ok(engine, "log_body_measurement", weight_kg=80.9,
                     measured_at=datetime(2026, 11, 16, 7, 5, tzinfo=TZ).isoformat(),
                     key="s3-weigh-1")  # fmt: skip
    second = await ok(engine, "log_body_measurement", weight_kg=80.5,
                      measured_at=datetime(2026, 11, 16, 7, 20, tzinfo=TZ).isoformat(),
                      key="s3-weigh-2")  # fmt: skip
    assert second["counting_weigh_in_id"] == first["measurement"]["id"]
    await ok(engine, "update_day", day=D, counting_weigh_in=second["measurement"]["id"],
             key="s3-pick-2nd")  # fmt: skip
    await ok(engine, "save_plan", day=D, planned_type="strength", key="s3-the-plan", items=[
        line("breakfast", ids["egg"], q(240)), line("breakfast", ids["nuggets"], q(100)),
        line("breakfast", ids["monterey"], q(30)),
        line("breakfast", ids["milk"], q(1, "package")),
        {"meal": "lunch", "text": "Eating out, log the real thing"},
        line("dinner", ids["shake"], q(1, "piece")),
    ])  # fmt: skip
    # 2. The server was unreachable; breakfast logged two hours later, naming its day, twice.
    late = datetime(2026, 11, 16, 11, 30, tzinfo=TZ)
    args = {"day": D, "meal": "breakfast", "key": "s3-breakfast",
            "adjustments": [adjust(ids["egg"], 232), adjust(ids["nuggets"], 100),
                            adjust(ids["monterey"], 29)]}  # fmt: skip
    first_try = await at(engine, late, "confirm_planned", **args)
    retry = await at(engine, late, "confirm_planned", **args)
    assert first_try == retry  # the retry writes nothing (I9)
    # Snacks from photos.
    for grams, key in ((5, "s3-jerky-1"), (20, "s3-jerky-2")):
        jerky = product(ids["jerky_snack"], q(grams), "estimated_photo", confidence=0.8)
        await ok(engine, "log_intake", meal="snack", key=key, items=[jerky])
    # 4. Two menu options with prices; the tool compares, the user chooses.
    menu = vector("day_total", "s3_day")["input"]["entries"]
    sandwich = next(e for e in menu if e.get("name") == "Spicy crispy chicken sandwich")
    options = await ok(engine, "propose_plan", day=D, meal="lunch", alternatives=[
        {"label": "Philly", "items": [free("Philly cheesesteak", q(350),
         {"kcal": 900, "protein_g": 45, "fat_g": 45, "carbs_g": 75}, "estimated_photo",
         price=219)]},
        {"label": "Sandwich", "items": [free("Spicy crispy chicken sandwich", q(300),
         sandwich["nutrients"], "estimated_photo", price=189)]},
    ])  # fmt: skip
    assert [a["price_vs_cheapest"] for a in options["alternatives"]] == [30, 0]
    # 3 and 5. Lunch out: each dish its own entry, grouped by the occasion.
    chile = next(e for e in menu if e.get("name") == "Cheese-stuffed battered chile")
    lunch = await ok(engine, "log_intake", meal="lunch", key="s3-lunch-out", items=[
        free("Spicy crispy chicken sandwich", q(300), sandwich["nutrients"], "estimated_photo",
             price=189, occasion="Restaurant"),
        product(ids["dark_lager"], q(1000, "ml"), "label_portion", occasion="Restaurant"),
        free("Cheese-stuffed battered chile", q(200), chile["nutrients"], "estimated_photo",
             occasion="Restaurant"),
    ])  # fmt: skip
    assert lunch["state"]["unconfirmed_plan"][0]["meal"] == "dinner"  # the placeholder is replaced
    # 6. Dinner confirmed; close.
    await ok(engine, "confirm_planned", day=D, meal="dinner", key="s3-the-dinner")
    closed = await ok(engine, "update_day", day=D, actual_type="strength", close=True,
                      key="s3-close-day")  # fmt: skip
    check_day(closed["state"], "s3_day")
    day = await ok(engine, "get_day", day=D)
    assert set(day["subtotals_by_occasion"]) == {"Restaurant"}


async def test_s4_cooking_at_home(engine: sa.Engine, ids: dict[str, int]) -> None:
    await ok(engine, "record_purchase", product_id=ids["shrimp"], quantity=q(1000),
             key="s4-shrimp-in")  # fmt: skip
    await ok(engine, "save_plan", day=D, planned_type="strength", key="s4-the-plan", items=[
        line("breakfast", ids["egg"], q(240)), line("breakfast", ids["bacon"], q(50)),
        line("breakfast", ids["surimi"], q(40)), line("breakfast", ids["linseed_bread"], q(80)),
        line("lunch", ids["ribeye"], q(200)), line("lunch", ids["shrimp"], q(200)),
        line("lunch", ids["linseed_bread"], q(80)), line("dinner", ids["shake"], q(1, "piece")),
    ])  # fmt: skip
    await ok(engine, "confirm_planned", day=D, meal="breakfast", key="s4-breakfast",
             adjustments=[adjust(ids["egg"], 238), adjust(ids["bacon"], 52),
                          adjust(ids["surimi"], 40), adjust(ids["linseed_bread"], 80)])  # fmt: skip
    # 3. Shrimp weighed thawed, the product's basis state, so the state is not said.
    lunch = await ok(engine, "confirm_planned", day=D, meal="lunch", key="s4-the-lunch",
                     adjustments=[adjust(ids["ribeye"], 212), adjust(ids["shrimp"], 225),
                                  adjust(ids["linseed_bread"], 76)])  # fmt: skip
    shrimp = next(e for e in lunch["entries"] if e["product_id"] == ids["shrimp"])
    assert shrimp["nutrients"]["kcal"] == pytest.approx(191.25)
    assert 1000 - stock(engine, ids["shrimp"]) == pytest.approx(264.7, abs=0.05)  # as sold
    # 4. A tablespoon of salsa macha, estimated.
    await ok(engine, "log_intake", meal="lunch", key="s4-macha-tbsp", items=[
        product(ids["salsa_macha"], q(1, "tbsp"), "estimated_description", confidence=0.8),
    ])  # fmt: skip
    await ok(engine, "confirm_planned", day=D, meal="dinner", key="s4-the-dinner")
    closed = await ok(engine, "update_day", day=D, actual_type="strength", close=True,
                      key="s4-close-day")  # fmt: skip
    check_day(closed["state"], "s4_day")


async def test_s5_night_out_across_midnight(engine: sa.Engine, ids: dict[str, int]) -> None:
    await ok(engine, "record_purchase", product_id=ids["egg"], quantity=q(1, "piece"),
             key="s5-egg-left")  # fmt: skip
    # 1. "I bought 29 eggs; with the one left that's 30."
    eggs = await ok(engine, "record_purchase", product_id=ids["egg"], quantity=q(29, "piece"),
                    stated_total=q(30, "piece"), key="s5-eggs-in")  # fmt: skip
    assert eggs["stock"]["pieces"] == pytest.approx(30)
    assert eggs["warnings"] == []
    await ok(engine, "save_plan", day=D, planned_type="rest", key="s5-the-plan", items=[
        line("breakfast", ids["tuna"], q(200)), line("breakfast", ids["monterey"], q(20)),
        line("breakfast", ids["milk"], q(1, "package")),
        line("breakfast", ids["linseed_bread"], q(70)),
        line("dinner", ids["shake"], q(1, "piece")),
    ])  # fmt: skip
    await ok(engine, "confirm_planned", day=D, meal="breakfast", key="s5-breakfast",
             adjustments=[adjust(ids["tuna"], 200), adjust(ids["monterey"], 19),
                          adjust(ids["linseed_bread"], 71)])  # fmt: skip
    # 2. 100 g of cheese bought, 10 g eaten right away.
    await ok(engine, "record_purchase", product_id=ids["monterey"], quantity=q(100),
             key="s5-cheese-in")  # fmt: skip
    await ok(engine, "log_intake", meal="snack", key="s5-cheese-10",
             items=[product(ids["monterey"], q(10))])  # fmt: skip
    # 4. At 03:30 on the 17th: everything belongs to the 16th (I11).
    night = datetime(2026, 11, 17, 3, 30, tzinfo=TZ)
    entries = vector("day_total", "s5_day_before_correction")["input"]["entries"]
    by_name = {e.get("name"): e for e in entries}
    await at(engine, night, "log_intake", meal="lunch", key="s5-pizza-sangria", items=[
        free("Half a hot honey pizza", q(450), by_name["Half a hot honey pizza"]["nutrients"],
             "estimated_photo"),
        free("Sangria, one glass", q(250, "ml"), by_name["Sangria, one glass"]["nutrients"],
             "estimated_photo"),
    ])  # fmt: skip
    night_out = await at(engine, night, "log_intake", meal="dinner", key="s5-the-drinks", items=[
        product(ids["lager"], q(710, "ml"), "label_portion"),
        free("Paloma", q(2000, "ml"), by_name["Paloma, first estimate 2 L"]["nutrients"],
             "estimated_description"),
    ])  # fmt: skip
    assert night_out["state"]["day"] == D
    # 7. Next morning, the forgotten dinner, naming its day, after the day was closed.
    await ok(engine, "update_day", day=D, close=True, key="s5-close-day")
    morning = datetime(2026, 11, 17, 9, tzinfo=TZ)
    shake = await at(engine, morning, "confirm_planned", day=D, meal="dinner",
                     key="s5-late-dinner")  # fmt: skip
    assert "day_closed" in [w["code"] for w in shake["warnings"]]
    check_day(shake["state"], "s5_day_before_correction")
    # 5. "The 2 L was mostly ice": the paloma is superseded, not edited.
    paloma = next(e for e in night_out["entries"] if e["name"] == "Paloma")
    corrected = vector("day_total", "s5_day_after_correction")["input"]["entries"]
    new_paloma = next(e for e in corrected if e.get("name") == "Paloma, corrected")
    fixed = await at(engine, morning, "correct_entry", entry_id=paloma["id"], key="s5-paloma-fix",
                     replacement=free("Paloma", q(600, "ml"), new_paloma["nutrients"],
                                      "estimated_description"))  # fmt: skip
    check_day(fixed["state"], "s5_day_after_correction")
    assert fixed["state"]["remaining"]["kcal"] == pytest.approx(2000 - 2987.2, abs=0.05)
    with engine.connect() as conn:  # the old row stays for audit (I8)
        old = conn.execute(
            sa.select(t.intake_entry.c.superseded_by).where(t.intake_entry.c.id == paloma["id"])
        ).scalar_one()
    assert old is not None
