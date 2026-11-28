"""Slice 5 through an MCP client: weigh-ins, update_day and a recategorized product
(requirements §2.5, §2.7; R1.13, R1.14)."""

from datetime import UTC, date, datetime
from typing import Any

import pytest
import sqlalchemy as sa
from mcp import Client

from health_planner.db import schema as t
from health_planner.server import build_server
from tests.test_get_day import DAY, SETTINGS, TZ, insert, seed_catalog, seed_rest_target
from tests.test_logging import egg_fields, ok, refused, stock

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def ids(engine: sa.Engine) -> dict[str, int]:
    with engine.begin() as conn:
        catalog = seed_catalog(conn)
        seed_rest_target(conn, date(2026, 11, 1))
        set_id = insert(
            conn,
            sa.insert(t.target_set).values(effective_from=date(2026, 11, 1), method="imported"),
        )
        conn.execute(
            sa.insert(t.target_by_day_type).values(
                target_set_id=set_id, day_type="strength", kcal=2450, protein_g=170,
                protein_g_max=200, fat_g_min=54,
            )
        )  # fmt: skip
    return catalog


def at(hour: int, minute: int = 0, day: int = 16) -> str:
    return datetime(2026, 11, day, hour, minute, tzinfo=TZ).isoformat()


async def weigh(engine: sa.Engine, kg: float, when: str, key: str) -> dict[str, Any]:
    return await ok(engine, "log_body_measurement", weight_kg=kg, measured_at=when, key=key)


async def test_s3_step_1_two_weigh_ins_and_the_users_choice(
    engine: sa.Engine, ids: dict[str, int]
) -> None:
    first = await weigh(engine, 80.9, at(7, 5), "weigh-first")
    assert first["measurement"]["counts_for_day"] is True
    assert first["measurement"]["condition"] == "morning, after waking"  # the usual one
    assert first["warnings"] == []
    second = await ok(engine, "log_body_measurement", weight_kg=80.4, measured_at=at(7, 20),
                      condition="after the bathroom", key="weigh-second")  # fmt: skip
    assert second["measurement"]["counts_for_day"] is False
    assert [w["code"] for w in second["warnings"]] == ["multiple_weigh_ins"]
    assert second["counting_weigh_in_id"] == first["measurement"]["id"]
    # The user prefers the second one.
    await ok(engine, "update_day", day=DAY.isoformat(),
             counting_weigh_in=second["measurement"]["id"], key="choose-second")  # fmt: skip
    day = await ok(engine, "get_day", day=DAY.isoformat())
    counting = [w["weight_kg"] for w in day["weigh_ins"] if w["counts_for_day"]]
    assert counting == [80.4]


async def test_a_weigh_in_before_the_cutoff_belongs_to_the_previous_day(
    engine: sa.Engine, ids: dict[str, int]
) -> None:
    data = await weigh(engine, 81.0, at(1, 30, day=17), "weigh-late1")
    assert data["measurement"]["id"] > 0
    with engine.connect() as conn:
        day = conn.execute(sa.select(t.body_measurement.c.day)).scalar_one()
    assert day == DAY  # 01:30 on the 17th is still the 16th (I11)


async def test_an_impossible_weight_is_refused(engine: sa.Engine, ids: dict[str, int]) -> None:
    code = await refused(engine, "log_body_measurement", weight_kg=8.1, measured_at=at(7),
                         key="weigh-typo")  # fmt: skip
    assert code == "out_of_range"


async def test_the_target_follows_the_actual_type(engine: sa.Engine, ids: dict[str, int]) -> None:
    await ok(engine, "save_plan", day=DAY.isoformat(), planned_type="strength", key="plan-type1",
             items=[{"meal": "dinner", "product_id": ids["shake"],
                     "quantity": {"value": 1, "unit": "piece"}}])  # fmt: skip
    before = await ok(engine, "get_day", day=DAY.isoformat())
    assert before["target"]["kcal"] == 2450
    # "Illness cancelled the workout": the day turns out to be rest.
    data = await ok(engine, "update_day", day=DAY.isoformat(), actual_type="rest", key="sick-day")
    assert data["state"]["day_type"]["effective"] == "rest"
    assert data["state"]["target"]["kcal"] == 2000


async def test_a_planned_type_needs_no_plan_and_survives_the_actual_one(
    engine: sa.Engine, ids: dict[str, int]
) -> None:
    # Planning starts from a target, before any plan is saved and with no template (2026-11-28).
    planned = await ok(engine, "update_day", day=DAY.isoformat(), planned_type="rest",
                       key="plan-rest")  # fmt: skip
    assert planned["state"]["day_type"] == {"planned": "rest", "actual": None,
                                            "effective": "rest"}  # fmt: skip
    assert planned["state"]["target"]["kcal"] == 2000
    # The session turned out to be strength: the target follows, the plan is not forgotten.
    done = await ok(engine, "update_day", day=DAY.isoformat(), actual_type="strength",
                    key="did-strength")  # fmt: skip
    assert done["state"]["day_type"] == {"planned": "rest", "actual": "strength",
                                         "effective": "strength"}  # fmt: skip
    assert done["state"]["target"]["kcal"] == 2450


async def test_closing_lists_what_is_pending_and_later_writes_warn(
    engine: sa.Engine, ids: dict[str, int]
) -> None:
    await ok(engine, "save_plan", day=DAY.isoformat(), planned_type="rest", key="plan-close",
             items=[{"meal": "dinner", "product_id": ids["shake"],
                     "quantity": {"value": 1, "unit": "piece"}}])  # fmt: skip
    closed = await ok(engine, "update_day", day=DAY.isoformat(), close=True, key="close-day1")
    assert closed["state"]["closed"] is True
    assert [p["product_name"] for p in closed["state"]["unconfirmed_plan"]] == ["Protein shake"]
    # At 00:40 on the 17th, "I had a yogurt after all": it lands on the closed 16th (S1 step 7).
    server = build_server(SETTINGS, engine, now=lambda: datetime(2026, 11, 17, 6, 40, tzinfo=UTC))
    async with Client(server) as client:
        result = await client.call_tool("log_intake", {
            "meal": "snack", "key": "late-yogurt",
            "items": [{"product_id": ids["yogurt"], "quantity": {"value": 125, "unit": "g"},
                       "provenance": "weighed"}],
        })  # fmt: skip
    assert result.structured_content is not None
    data = result.structured_content
    assert data["state"]["day"] == DAY.isoformat()
    assert "day_closed" in [w["code"] for w in data["warnings"]]


async def test_s2_step_5_a_product_no_longer_bought_becomes_one_off(
    engine: sa.Engine, ids: dict[str, int]
) -> None:
    await ok(engine, "record_purchase", product_id=ids["egg"],
             quantity={"value": 600, "unit": "g"}, key="egg-buy-600")  # fmt: skip
    wrong = await refused(
        engine, "propose_product", fields=egg_fields(category="one_off", kcal=150),
        source="label", supersedes=ids["egg"], reason="recategorized", key="recat-wrong",
    )  # fmt: skip
    assert wrong == "invalid_argument"  # a recategorization changes nothing else
    proposed = await ok(
        engine, "propose_product", fields=egg_fields(category="one_off"), source="label",
        supersedes=ids["egg"], reason="recategorized", key="recat-egg1",
    )  # fmt: skip
    new_id = proposed["product"]["id"]
    confirmed = await ok(engine, "confirm_product", product_id=new_id, key="recat-conf")
    assert confirmed["days_changed"] == []
    assert stock(engine, new_id) == pytest.approx(600)  # stock moved with the product
    assert (await ok(engine, "search_products", query="egg"))["matches"] == []
    found = await ok(engine, "search_products", query="egg", include_one_off=True)
    assert [m["id"] for m in found["matches"]] == [new_id]


async def test_a_label_per_portion_is_stored_per_100_by_the_server(
    engine: sa.Engine, ids: dict[str, int]
) -> None:
    # An imported label prints per 14 g; the model passes it as printed (R4.12, 2026-11-28).
    fields = {"name": "Marshmallows", "category": "one_off", "unit": "g", "basis_quantity": 14,
              "basis_unit": "g", "kcal": 45, "protein_g": 0, "fat_g": 0, "carbs_g": 11}  # fmt: skip
    proposed = await ok(
        engine, "propose_product", fields=fields, source="label", key="marshmallows"
    )
    product = proposed["product"]
    assert product["basis_quantity"] == 100
    assert product["kcal"] == pytest.approx(45 * 100 / 14)
    assert product["carbs_g"] == pytest.approx(11 * 100 / 14)
    assert (product["printed_basis_quantity"], product["printed_basis_unit"]) == (14, "g")
    # A basis in pieces, as a generic egg has, stays per piece.
    piece = {"name": "Egg", "category": "staple", "unit": "piece", "basis_quantity": 1,
             "basis_unit": "piece", "piece_weight_g": 61, "kcal": 77,
             "protein_g": 6.8}  # fmt: skip
    egg = await ok(engine, "propose_product", fields=piece, source="generic", key="egg-per-piece")
    assert egg["product"]["basis_quantity"] == 1
    assert egg["product"]["printed_basis_quantity"] is None
