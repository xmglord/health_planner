"""Slice 2 through an MCP client, as the connector calls it: search, log, correct, propose and
confirm (requirements §2.2, §2.4, §2.5)."""

from datetime import UTC, date, datetime
from typing import Any

import pytest
import sqlalchemy as sa
from mcp import Client

from health_planner.db import schema as t
from health_planner.server import build_server
from tests.test_get_day import DAY, SETTINGS, seed_catalog, seed_rest_target

pytestmark = pytest.mark.anyio

NOW = datetime(2026, 11, 16, 20, tzinfo=UTC)  # 14:00 in Mexico City: diet day 2026-11-16


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def ids(engine: sa.Engine) -> dict[str, int]:
    with engine.begin() as conn:
        catalog = seed_catalog(conn)
        seed_rest_target(conn, date(2026, 11, 1))
        conn.execute(sa.insert(t.day).values(date=DAY, planned_type="rest"))
    return catalog


async def call(engine: sa.Engine, tool: str, **arguments: Any) -> tuple[bool, dict[str, Any]]:
    server = build_server(SETTINGS, engine, now=lambda: NOW)
    async with Client(server) as client:
        result = await client.call_tool(tool, arguments)
    assert result.structured_content is not None, result.content
    return result.is_error, result.structured_content


async def ok(engine: sa.Engine, tool: str, **arguments: Any) -> dict[str, Any]:
    is_error, data = await call(engine, tool, **arguments)
    assert not is_error, data
    return data


async def refused(engine: sa.Engine, tool: str, **arguments: Any) -> str:
    is_error, data = await call(engine, tool, **arguments)
    assert is_error, data
    code: str = data["code"]
    return code


def egg(grams: float, **extra: Any) -> dict[str, Any]:
    return {"quantity": {"value": grams, "unit": "g"}, "provenance": "weighed", **extra}


def count(engine: sa.Engine, table: sa.Table) -> int:
    with engine.connect() as conn:
        return int(conn.execute(sa.select(sa.func.count()).select_from(table)).scalar_one())


def stock(engine: sa.Engine, product_id: int) -> float:
    with engine.connect() as conn:
        return float(
            conn.execute(
                sa.select(sa.func.coalesce(sa.func.sum(t.inventory_movement.c.quantity), 0)).where(
                    t.inventory_movement.c.product_id == product_id
                )
            ).scalar_one()
        )


# search_products ----------------------------------------------------------------------------


async def test_search_ignores_case_and_accents(engine: sa.Engine, ids: dict[str, int]) -> None:
    data = await ok(engine, "search_products", query="SALSA mácha")
    assert [m["name"] for m in data["matches"]] == ["Salsa macha"]


async def test_search_hides_proposed_and_one_off_unless_asked(
    engine: sa.Engine, ids: dict[str, int]
) -> None:
    with engine.begin() as conn:
        conn.execute(
            sa.update(t.product).where(t.product.c.id == ids["egg"]).values(category="one_off")
        )
    assert (await ok(engine, "search_products", query="egg"))["matches"] == []
    found = await ok(engine, "search_products", query="egg", include_one_off=True)
    assert [m["id"] for m in found["matches"]] == [ids["egg"]]


# log_intake ---------------------------------------------------------------------------------


async def test_log_a_weighed_product(engine: sa.Engine, ids: dict[str, int]) -> None:
    data = await ok(
        engine, "log_intake", meal="breakfast", items=[egg(120, product_id=ids["egg"])],
        key="log-egg-1",
    )  # fmt: skip
    assert data["state"]["totals"]["kcal"]["value"] == pytest.approx(171.6)  # 143 per 100 g
    assert data["state"]["remaining"]["kcal"] == pytest.approx(2000 - 171.6)
    assert [e["name"] for e in data["entries"]] == ["Egg"]
    # Consumption leaves stock as a movement (I7); nothing was bought, so it is negative.
    assert stock(engine, ids["egg"]) == pytest.approx(-120)
    assert [w["code"] for w in data["warnings"]] == ["negative_stock"]


async def test_a_retry_with_the_same_key_writes_nothing(
    engine: sa.Engine, ids: dict[str, int]
) -> None:
    args = {"meal": "breakfast", "items": [egg(120, product_id=ids["egg"])], "key": "retry-key-1"}
    first = await ok(engine, "log_intake", **args)
    second = await ok(engine, "log_intake", **args)
    assert first == second
    assert count(engine, t.intake_entry) == 1
    args["items"] = [egg(100, product_id=ids["egg"])]
    assert await refused(engine, "log_intake", **args) == "idempotency_conflict"


async def test_a_free_estimate_below_the_threshold_is_refused_until_kept(
    engine: sa.Engine, ids: dict[str, int]
) -> None:
    tacos = {
        "name": "Tacos al pastor",
        "quantity": {"value": 300, "unit": "g"},
        "nutrients": {"kcal": 650, "protein_g": 35},
        "provenance": "estimated_photo",
        "confidence": 0.4,
        "occasion": "Taquería",
    }
    args = {"meal": "dinner", "items": [tacos], "key": "tacos-0001"}
    assert await refused(engine, "log_intake", **args) == "low_confidence"
    assert count(engine, t.intake_entry) == 0
    data = await ok(engine, "log_intake", **args | {"accept_low_confidence": True})
    totals = data["state"]["totals"]
    assert totals["kcal"]["value"] == 650
    assert totals["fat_g"] == {"value": None, "coverage_pct": 0.0}  # unknown stays unknown (I4)
    assert data["state"]["energy_split"] == {"measured": 0.0, "estimated": 650.0}
    assert count(engine, t.inventory_movement) == 0  # a free item has no stock


@pytest.mark.parametrize(
    ("item", "code"),
    [
        ({"product_id": 9999, "quantity": {"value": 1, "unit": "g"}, "provenance": "weighed"},
         "not_found"),
        ({"name": "Soup", "quantity": {"value": 1, "unit": "piece"}, "nutrients": {"kcal": 100},
          "provenance": "estimated_description", "confidence": 0.9}, "invalid_argument"),
        ({"name": "Soup", "quantity": {"value": 10, "unit": "g"}, "nutrients": {"kcal": 500},
          "provenance": "estimated_description", "confidence": 0.9}, "out_of_range"),
        ({"product_id": "egg", "quantity": {"value": 6000, "unit": "g"}, "provenance": "weighed"},
         "out_of_range"),
    ],
)  # fmt: skip
async def test_refusals_write_nothing(
    engine: sa.Engine, ids: dict[str, int], item: dict[str, Any], code: str
) -> None:
    if item.get("product_id") == "egg":
        item = item | {"product_id": ids["egg"]}
    good = egg(50, product_id=ids["egg"])
    assert await refused(engine, "log_intake", meal="lunch", items=[good, item],
                         key="refusal-1") == code  # fmt: skip
    assert count(engine, t.intake_entry) == 0
    assert count(engine, t.inventory_movement) == 0


async def test_a_proposed_product_cannot_be_logged(engine: sa.Engine, ids: dict[str, int]) -> None:
    with engine.begin() as conn:
        conn.execute(
            sa.update(t.product).where(t.product.c.id == ids["egg"]).values(status="proposed")
        )
    item = egg(50, product_id=ids["egg"])
    assert await refused(engine, "log_intake", meal="lunch", items=[item],
                         key="proposed-1") == "product_not_confirmed"  # fmt: skip


async def test_a_write_to_a_closed_day_warns(engine: sa.Engine, ids: dict[str, int]) -> None:
    with engine.begin() as conn:
        conn.execute(sa.update(t.day).where(t.day.c.date == DAY).values(closed_at=NOW))
    data = await ok(engine, "log_intake", meal="snack", items=[egg(60, product_id=ids["egg"])],
                    key="closed-day-1", day=DAY.isoformat())  # fmt: skip
    assert "day_closed" in [w["code"] for w in data["warnings"]]


# correct_entry ------------------------------------------------------------------------------


async def test_correct_supersedes_and_returns_the_stock(
    engine: sa.Engine, ids: dict[str, int]
) -> None:
    logged = await ok(engine, "log_intake", meal="breakfast",
                      items=[egg(120, product_id=ids["egg"])], key="to-correct")  # fmt: skip
    entry_id = logged["entries"][0]["id"]
    data = await ok(engine, "correct_entry", entry_id=entry_id,
                    replacement=egg(180, product_id=ids["egg"]), key="correct-1")  # fmt: skip
    assert data["superseded_entry_id"] == entry_id
    assert data["new_entry"]["quantity"] == 180
    assert data["state"]["totals"]["kcal"]["value"] == pytest.approx(257.4)
    assert stock(engine, ids["egg"]) == pytest.approx(-180)  # reversed, then consumed again
    assert count(engine, t.intake_entry) == 2  # the old row stays for audit (I8)
    again = await refused(engine, "correct_entry", entry_id=entry_id, remove=True, key="correct-2")
    assert again == "invalid_argument"


async def test_remove_an_entry(engine: sa.Engine, ids: dict[str, int]) -> None:
    logged = await ok(engine, "log_intake", meal="breakfast",
                      items=[egg(120, product_id=ids["egg"])], key="to-remove")  # fmt: skip
    data = await ok(engine, "correct_entry", entry_id=logged["entries"][0]["id"], remove=True,
                    key="remove-1")  # fmt: skip
    assert data["new_entry"] is None
    assert data["state"]["totals"]["kcal"] == {"value": 0.0, "coverage_pct": None}
    assert stock(engine, ids["egg"]) == 0
    assert data["warnings"] == []


# propose_product and confirm_product --------------------------------------------------------

YOGURT = {
    "name": "Greek yogurt natural",
    "brand": "Example",
    "category": "staple",
    "unit": "g",
    "basis_quantity": 100,
    "basis_unit": "g",
    "kcal": 59,
    "protein_g": 10,
    "fat_g": 0.4,
    "carbs_g": 3.6,
    "package_quantity": 1000,
}


async def test_a_proposal_is_logged_only_after_confirmation(
    engine: sa.Engine, ids: dict[str, int]
) -> None:
    proposed = await ok(engine, "propose_product", fields=YOGURT, source="label", key="prop-1-key")
    pid = proposed["product"]["id"]
    assert proposed["product"]["status"] == "proposed"
    assert proposed["warnings"] == []
    item = {"product_id": pid, "quantity": {"value": 200, "unit": "g"}, "provenance": "weighed"}
    assert await refused(engine, "log_intake", meal="snack", items=[item],
                         key="yog-early") == "product_not_confirmed"  # fmt: skip
    await ok(engine, "confirm_product", product_id=pid, key="conf-1-key")
    data = await ok(engine, "log_intake", meal="snack", items=[item], key="yog-later")
    assert data["state"]["totals"]["protein_g"]["value"] == pytest.approx(20)


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"unit": "piece", "basis_unit": "piece", "basis_quantity": 1}, "invalid_argument"),
        ({"kcal": 1500}, "out_of_range"),
    ],
)
async def test_a_proposal_is_checked_against_the_bounds(
    engine: sa.Engine, change: dict[str, Any], code: str
) -> None:
    fields = YOGURT | change
    assert await refused(engine, "propose_product", fields=fields, source="label",
                         key="bounds-1") == code  # fmt: skip


async def test_energy_the_macros_cannot_explain_warns(engine: sa.Engine) -> None:
    data = await ok(engine, "propose_product", fields=YOGURT | {"kcal": 95}, source="label",
                    key="mismatch-1")  # fmt: skip
    assert [w["code"] for w in data["warnings"]] == ["macro_energy_mismatch"]


async def test_a_transcription_error_fixes_history(engine: sa.Engine, ids: dict[str, int]) -> None:
    with engine.begin() as conn:
        conn.execute(
            sa.insert(t.inventory_movement).values(
                product_id=ids["egg"], kind="purchase", quantity=1800, occurred_at=NOW
            )
        )
    await ok(engine, "log_intake", meal="breakfast", items=[egg(100, product_id=ids["egg"])],
             key="hist-1-key", day=DAY.isoformat())  # fmt: skip
    fixed = await ok(
        engine, "propose_product", fields=egg_fields(kcal=155), source="label", key="fix-prop",
        supersedes=ids["egg"], reason="transcription_error",
    )  # fmt: skip
    confirmed = await ok(engine, "confirm_product", product_id=fixed["product"]["id"],
                         key="fix-conf")  # fmt: skip
    assert confirmed["days_changed"] == [DAY.isoformat()]
    day = await ok(engine, "get_day", day=DAY.isoformat())
    assert day["totals"]["kcal"]["value"] == pytest.approx(155)  # past entries resolve to the fix
    # What is on hand moves too: it was always the corrected product (2026-10-31's rib eye).
    assert stock(engine, ids["egg"]) == pytest.approx(0)
    assert stock(engine, fixed["product"]["id"]) == pytest.approx(1700)


async def test_a_changed_label_keeps_history_and_moves_stock(
    engine: sa.Engine, ids: dict[str, int]
) -> None:
    with engine.begin() as conn:
        conn.execute(
            sa.insert(t.inventory_movement).values(
                product_id=ids["egg"], kind="purchase", quantity=1800, occurred_at=NOW
            )
        )
    await ok(engine, "log_intake", meal="breakfast", items=[egg(100, product_id=ids["egg"])],
             key="label-1-key", day=DAY.isoformat())  # fmt: skip
    new = await ok(
        engine, "propose_product", fields=egg_fields(kcal=150), source="label", key="label-prop",
        supersedes=ids["egg"], reason="label_changed",
    )  # fmt: skip
    new_id = new["product"]["id"]
    confirmed = await ok(engine, "confirm_product", product_id=new_id, key="label-conf")
    assert confirmed["days_changed"] == []
    day = await ok(engine, "get_day", day=DAY.isoformat())
    assert day["totals"]["kcal"]["value"] == pytest.approx(143)  # history keeps the old label
    assert stock(engine, ids["egg"]) == pytest.approx(0)
    assert stock(engine, new_id) == pytest.approx(1700)
    # A new write with the old id uses the current product.
    data = await ok(engine, "log_intake", meal="lunch", items=[egg(100, product_id=ids["egg"])],
                    key="label-2-key", day=DAY.isoformat())  # fmt: skip
    assert data["entries"][0]["product_id"] == new_id


def egg_fields(**change: Any) -> dict[str, Any]:
    return {
        "name": "Egg",
        "category": "staple",
        "unit": "g",
        "basis_quantity": 100,
        "basis_unit": "g",
        "kcal": 143,
        "protein_g": 12.6,
        "fat_g": 9.5,
        "carbs_g": 0.7,
        "piece_weight_g": 60,
        "package_quantity": 1800,
    } | change
