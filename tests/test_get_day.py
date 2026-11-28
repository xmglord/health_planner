"""get_day through an MCP client, as the connector calls it (requirements section 2.2)."""

import json
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import jsonschema  # type: ignore[import-untyped]  # via mcp; no stubs pinned
import pytest
import sqlalchemy as sa
from mcp import Client

from health_planner.config import Settings
from health_planner.db import schema as t
from health_planner.domain.days import diet_day
from health_planner.server import build_server
from tests.test_shared_vectors import assert_matches

pytestmark = pytest.mark.anyio

VECTORS = Path(__file__).resolve().parent.parent / "test_vectors"
TZ = ZoneInfo("America/Mexico_City")
SETTINGS = Settings(database_url="unused", time_zone=TZ, day_cutoff=time(4))
DAY = date(2026, 11, 16)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def insert(conn: sa.Connection, statement: sa.Insert) -> int:
    key = conn.execute(statement).inserted_primary_key
    assert key is not None
    return int(key[0])


def seed_catalog(conn: sa.Connection) -> dict[str, int]:
    """The synthetic catalog of test_vectors, as confirmed products."""
    ids = {}
    catalog = json.loads((VECTORS / "catalog.json").read_text())["products"]
    for key, p in catalog.items():
        row = {k: v for k, v in p.items() if k != "nutrients"} | p["nutrients"]
        row["status"] = "confirmed"
        ids[key] = insert(conn, sa.insert(t.product).values(**row))
    return ids


def seed_rest_target(conn: sa.Connection, effective_from: date) -> None:
    target_set_id = insert(
        conn, sa.insert(t.target_set).values(effective_from=effective_from, method="imported")
    )
    conn.execute(
        sa.insert(t.target_by_day_type).values(
            target_set_id=target_set_id,
            day_type="rest",
            kcal=2000,
            protein_g=170,
            protein_g_max=200,
            fat_g_min=44,
        )
    )


def vector(suite: str, case_id: str) -> dict[str, Any]:
    cases = json.loads((VECTORS / f"{suite}.json").read_text())["cases"]
    case: dict[str, Any] = next(c for c in cases if c["id"] == case_id)
    return case


async def call_get_day(
    engine: sa.Engine, arguments: dict[str, Any], now: datetime | None = None
) -> dict[str, Any]:
    server = build_server(
        SETTINGS, engine, now=lambda: now or datetime(2026, 11, 16, 18, tzinfo=UTC)
    )
    async with Client(server) as client:
        result = await client.call_tool("get_day", arguments)
    assert not result.is_error, result.content
    assert result.structured_content is not None
    data: dict[str, Any] = result.structured_content
    return data


async def test_s1_day_matches_the_vector(engine: sa.Engine) -> None:
    case = vector("day_total", "s1_day")
    with engine.begin() as conn:
        ids = seed_catalog(conn)
        seed_rest_target(conn, date(2026, 11, 1))
        conn.execute(sa.insert(t.day).values(date=DAY, planned_type="rest"))
        for i, e in enumerate(case["input"]["entries"]):
            conn.execute(
                sa.insert(t.intake_entry).values(
                    day=DAY,
                    meal="lunch",
                    logged_at=datetime(2026, 11, 16, 14, i, tzinfo=UTC),
                    product_id=ids[e["product"]],
                    quantity=e["quantity"]["value"],
                    unit=e["quantity"]["unit"],
                    quantity_state=e["quantity"]["state"],
                    provenance=e["provenance"],
                )
            )

    data = await call_get_day(engine, {"day": DAY.isoformat()})

    expected = case["expected"]
    assert_matches(data["totals"], expected["totals"], 1e-6)
    assert_matches(data["energy_split"], expected["energy_split"], 1e-6)
    assert_matches(data["remaining"], expected["remaining"], 1e-6)
    assert data["day_type"] == {"planned": "rest", "actual": None, "effective": "rest"}
    assert data["target"]["kcal"] == 2000
    assert len(data["entries"]) == 6
    assert data["closed"] is False


async def test_without_a_day_it_uses_the_diet_day(engine: sa.Engine) -> None:
    # 00:40 local on the 17th is still the 16th before the 04:00 cutoff (R1.10).
    now = datetime(2026, 11, 17, 0, 40, tzinfo=TZ)
    data = await call_get_day(engine, {}, now=now)
    assert data["day"] == "2026-11-16"


async def test_an_empty_day_without_a_target(engine: sa.Engine) -> None:
    data = await call_get_day(engine, {"day": DAY.isoformat()})
    assert data["target"] is None
    assert data["totals"]["kcal"] == {"value": 0.0, "coverage_pct": None}
    assert data["remaining"] == {"kcal": None, "protein_g": None, "protein_g_to_max": None}
    assert data["unconfirmed_plan"] == []


async def test_plan_items_report_their_status(engine: sa.Engine) -> None:
    with engine.begin() as conn:
        ids = seed_catalog(conn)
        confirmed = insert(
            conn,
            sa.insert(t.plan_item).values(
                day=DAY, meal="breakfast", product_id=ids["egg"], quantity=240, unit="g"
            ),
        )
        conn.execute(
            sa.insert(t.plan_item).values(
                day=DAY, meal="dinner", product_id=ids["shake"], quantity=1, unit="piece"
            )
        )
        conn.execute(
            sa.insert(t.plan_item).values(day=DAY, meal="lunch", placeholder_text="Eating out")
        )
        conn.execute(
            sa.insert(t.intake_entry).values(
                day=DAY,
                meal="breakfast",
                logged_at=datetime(2026, 11, 16, 15, tzinfo=UTC),
                product_id=ids["egg"],
                quantity=242,
                unit="g",
                provenance="weighed",
                plan_item_id=confirmed,
            )
        )
        conn.execute(
            sa.insert(t.intake_entry).values(
                day=DAY,
                meal="lunch",
                logged_at=datetime(2026, 11, 16, 20, tzinfo=UTC),
                free_item_name="Sandwich",
                free_kcal=750,
                quantity=300,
                unit="g",
                provenance="estimated_photo",
                confidence=0.7,
                occasion="Restaurant",
            )
        )

    data = await call_get_day(engine, {"day": DAY.isoformat()})

    statuses = {p["meal"]: p["status"] for p in data["plan"]}
    assert statuses == {"breakfast": "confirmed", "dinner": "pending", "lunch": "replaced"}
    assert [p["meal"] for p in data["unconfirmed_plan"]] == ["dinner"]
    assert data["subtotals_by_occasion"]["Restaurant"]["kcal"] == 750
    assert data["energy_split"]["estimated"] == 750


def test_diet_day_cutoff() -> None:
    assert diet_day(datetime(2026, 11, 17, 3, 59, tzinfo=TZ), TZ, time(4)) == date(2026, 11, 16)
    assert diet_day(datetime(2026, 11, 17, 4, 0, tzinfo=TZ), TZ, time(4)) == date(2026, 11, 17)
    # A UTC moment converts to local time first: 09:30 UTC is 03:30 in Mexico City.
    assert diet_day(datetime(2026, 11, 17, 9, 30, tzinfo=UTC), TZ, time(4)) == date(2026, 11, 16)


def _format_checker() -> jsonschema.FormatChecker:
    """RFC 3339 formats as Claude Code checks them: date-time and time need an offset.
    jsonschema skips these formats unless an optional package is installed, so they are here."""
    checker = jsonschema.FormatChecker(formats=())

    def date_time(value: object) -> bool:
        return not isinstance(value, str) or datetime.fromisoformat(value).tzinfo is not None

    def time_of_day(value: object) -> bool:
        return not isinstance(value, str) or time.fromisoformat(value).tzinfo is not None

    checker.checks("date-time", raises=ValueError)(date_time)
    checker.checks("time", raises=ValueError)(time_of_day)
    return checker


async def test_output_passes_its_schema_formats(engine: sa.Engine) -> None:
    # Rows as SQLite gives them back after a restart: naive moments that are UTC (2026-11-26).
    with engine.begin() as conn:
        ids = seed_catalog(conn)
        conn.execute(
            sa.insert(t.plan_item).values(
                day=DAY,
                meal="breakfast",
                planned_time=time(8, 30),
                product_id=ids["egg"],
                quantity=240,
                unit="g",
            )
        )
        conn.execute(
            sa.insert(t.intake_entry).values(
                day=DAY,
                meal="breakfast",
                logged_at=datetime(2026, 11, 16, 14, 38, 27, 310718),
                product_id=ids["egg"],
                quantity=242,
                unit="g",
                provenance="weighed",
            )
        )
        conn.execute(
            sa.insert(t.body_measurement).values(
                day=DAY,
                measured_at=datetime(2026, 11, 16, 13, 5),
                weight_kg=80,
                counts_for_day=True,
            )
        )
        conn.execute(
            sa.insert(t.body_measurement).values(day=DAY, weight_kg=80.5, counts_for_day=False)
        )

    server = build_server(SETTINGS, engine, now=lambda: datetime(2026, 11, 16, 18, tzinfo=UTC))
    async with Client(server) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        result = await client.call_tool("get_day", {"day": DAY.isoformat()})
    assert not result.is_error, result.content
    data = result.structured_content
    assert data is not None

    jsonschema.validate(data, tools["get_day"].output_schema, format_checker=_format_checker())
    assert data["entries"][0]["logged_at"] == "2026-11-16T14:38:27.310718Z"
    assert data["plan"][0]["planned_time"] == "08:30"
