"""Slice 4 through an MCP client: purchases, recounts, stock-outs, inventory and the shopping
list, walked along the pantry steps of S1, S2 and S5 (requirements §1, §2.2, §2.6)."""

from datetime import date, timedelta
from typing import Any

import pytest
import sqlalchemy as sa

from health_planner.db import schema as t
from tests.test_get_day import DAY, seed_catalog, seed_rest_target
from tests.test_logging import count, ok, refused
from tests.test_plan import line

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


def g(value: float) -> dict[str, Any]:
    return {"value": value, "unit": "g"}


def pcs(value: float) -> dict[str, Any]:
    return {"value": value, "unit": "piece"}


async def buy(engine: sa.Engine, product_id: int, q: dict[str, Any], key: str) -> dict[str, Any]:
    return await ok(engine, "record_purchase", product_id=product_id, quantity=q, key=key)


async def test_s5_purchase_with_a_stated_total(engine: sa.Engine, ids: dict[str, int]) -> None:
    await buy(engine, ids["egg"], pcs(1), "egg-left-1")
    data = await ok(engine, "record_purchase", product_id=ids["egg"], quantity=pcs(29),
                    stated_total=pcs(30), key="s5-eggs-29")  # fmt: skip
    assert data["stock"]["pieces"] == pytest.approx(30)
    assert data["warnings"] == []
    off = await ok(engine, "record_purchase", product_id=ids["egg"], quantity=pcs(6),
                   stated_total=pcs(38), key="eggs-off-1")  # fmt: skip
    assert [w["code"] for w in off["warnings"]] == ["stated_total_mismatch"]
    assert off["warnings"][0]["details"]["computed"] == pytest.approx(36 * 60)


async def test_s2_recount_writes_the_difference(engine: sa.Engine, ids: dict[str, int]) -> None:
    await buy(engine, ids["bun"], pcs(4), "bun-open-1")
    await buy(engine, ids["bun"], pcs(8), "bun-buy-8")
    data = await ok(engine, "recount", product_id=ids["bun"], counted=pcs(13), key="bun-recount")
    assert data["kind"] == "adjustment"
    assert data["quantity"] == pytest.approx(62)  # +1 piece
    assert data["warnings"] == []
    again = await ok(engine, "recount", product_id=ids["bun"], counted=pcs(11), key="bun-again1")
    assert [w["code"] for w in again["warnings"]] == ["recount_difference"]  # -2 pieces


async def test_s1_stock_out_leaves_the_day_alone(engine: sa.Engine, ids: dict[str, int]) -> None:
    await buy(engine, ids["egg"], pcs(25), "egg-buy-25")
    data = await ok(engine, "record_stock_out", product_id=ids["egg"], quantity=pcs(2),
                    reason="other_use", key="egg-out-2")  # fmt: skip
    assert data["quantity"] == pytest.approx(-120)
    assert data["stock"]["pieces"] == pytest.approx(23)
    assert count(engine, t.intake_entry) == 0
    day = await ok(engine, "get_day", day=DAY.isoformat())
    assert day["totals"]["kcal"]["value"] == 0


async def test_s2_stock_out_all(engine: sa.Engine, ids: dict[str, int]) -> None:
    await buy(engine, ids["ribeye"], g(450), "ribeye-buy")
    data = await ok(engine, "record_stock_out", product_id=ids["ribeye"], all=True,
                    reason="other_use", key="ribeye-out")  # fmt: skip
    assert data["stock"]["stock"] == 0
    code = await refused(engine, "record_stock_out", product_id=ids["ribeye"], all=True,
                         reason="waste", key="ribeye-out2")  # fmt: skip
    assert code == "invalid_argument"  # nothing left


async def test_s2_shopping_list(engine: sa.Engine, ids: dict[str, int]) -> None:
    """Three days of plan against the pantry of S2 step 6."""
    days = [DAY + timedelta(days=i) for i in range(3)]
    per_day = {"egg": 240, "linseed_bread": 70, "monterey": 30, "bun": 124}
    for d in days:
        await ok(engine, "save_plan", day=d.isoformat(), key=f"plan-{d.isoformat()}",
                 items=[line("breakfast", ids[k], v) for k, v in per_day.items()])  # fmt: skip
    for k, v in {"egg": 300, "linseed_bread": 400, "monterey": 60, "bun": 13 * 62}.items():
        await buy(engine, ids[k], g(v), f"pantry-{k}")
    data = await ok(engine, "get_shopping_list", from_day=days[0].isoformat(),
                    to_day=days[-1].isoformat())  # fmt: skip
    rows = {r["name"]: r for r in data["items"]}
    assert set(rows) == {"Egg", "Monterey Jack cheese"}  # bread and buns have enough (R1.3)
    assert rows["Egg"]["short"] == pytest.approx(420)
    assert rows["Egg"]["packages_to_buy"] == 1
    assert rows["Monterey Jack cheese"]["short"] == pytest.approx(30)


async def test_s2_step_9_what_is_left_comes_from_movements(
    engine: sa.Engine, ids: dict[str, int]
) -> None:
    await buy(engine, ids["yogurt"], g(1000), "yogurt-buy")
    eaten = {"product_id": ids["yogurt"], "quantity": g(250), "provenance": "weighed"}
    await ok(engine, "log_intake", meal="snack", key="yogurt-eaten", items=[eaten])
    data = await ok(engine, "get_inventory", product_ids=[ids["yogurt"]])
    assert data["products"][0]["stock"] == pytest.approx(750)
    everything = await ok(engine, "get_inventory")
    assert [p["product_id"] for p in everything["products"]] == [ids["yogurt"]]


async def test_a_proposed_product_cannot_be_bought(engine: sa.Engine, ids: dict[str, int]) -> None:
    with engine.begin() as conn:
        conn.execute(
            sa.update(t.product).where(t.product.c.id == ids["egg"]).values(status="proposed")
        )
    code = await refused(engine, "record_purchase", product_id=ids["egg"], quantity=pcs(6),
                         key="buy-proposed")  # fmt: skip
    assert code == "product_not_confirmed"
