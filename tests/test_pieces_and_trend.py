"""Whole pieces with their measured weight, and the weight trend, through an MCP client
(requirements R2.18-R2.20)."""

from collections.abc import Mapping
from datetime import date, datetime, timedelta
from typing import Any

import pytest
import sqlalchemy as sa

from health_planner.db import schema as t
from tests.test_get_day import DAY, TZ
from tests.test_logging import count, ok, refused, stock
from tests.test_logging import ids as ids  # the fixture
from tests.test_plan import line

pytestmark = pytest.mark.anyio

TORTILLA_KCAL_PER_G = 2.18


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def tortillas(grams: float, pieces: float | None, product_id: int) -> dict[str, Any]:
    item: dict[str, Any] = {
        "product_id": product_id,
        "quantity": {"value": grams, "unit": "g"},
        "provenance": "weighed",
    }
    if pieces is not None:
        item["pieces"] = pieces
    return item


async def buy_ten(engine: sa.Engine, product_id: int) -> None:
    await ok(
        engine,
        "record_purchase",
        product_id=product_id,
        quantity={"value": 10, "unit": "piece"},
        key="buy-tortillas",
    )


async def test_weight_gives_the_values_and_pieces_leave_the_stock(
    engine: sa.Engine, ids: dict[str, int]
) -> None:
    tortilla = ids["tortilla"]
    await buy_ten(engine, tortilla)
    data = await ok(
        engine, "log_intake", day=DAY.isoformat(), meal="lunch", key="log-tortillas",
        items=[tortillas(131, 4, tortilla)],
    )  # fmt: skip
    entry = data["entries"][0]
    assert entry["pieces"] == 4
    assert entry["nutrients"]["kcal"] == pytest.approx(131 * TORTILLA_KCAL_PER_G)
    assert stock(engine, tortilla) == pytest.approx(6)  # not 10 - 131 / 30 = 5.63
    # Without pieces, the old behaviour: the weight over the average piece.
    await ok(
        engine, "log_intake", day=DAY.isoformat(), meal="dinner", key="log-tortilla-2",
        items=[tortillas(33, None, tortilla)],
    )  # fmt: skip
    assert stock(engine, tortilla) == pytest.approx(6 - 33 / 30)


async def test_implausible_pieces_are_refused_and_write_nothing(
    engine: sa.Engine, ids: dict[str, int]
) -> None:
    for item, code in (
        (tortillas(131, 40, ids["tortilla"]), "out_of_range"),  # 3.3 g a tortilla
        (tortillas(120, 2, ids["egg"]), "invalid_argument"),  # stock kept in grams
        (
            {**tortillas(4, 4, ids["tortilla"]), "quantity": {"value": 4, "unit": "piece"}},
            "invalid_argument",
        ),
    ):
        assert (
            await refused(
                engine, "log_intake", day=DAY.isoformat(), meal="lunch", key="bad-pieces",
                items=[item],
            )
            == code
        )  # fmt: skip
    assert count(engine, t.intake_entry) == 0
    assert count(engine, t.inventory_movement) == 0


async def test_confirm_planned_takes_pieces_with_the_weight(
    engine: sa.Engine, ids: dict[str, int]
) -> None:
    tortilla = ids["tortilla"]
    await buy_ten(engine, tortilla)
    await ok(
        engine, "save_plan", day=DAY.isoformat(), key="plan-tortillas",
        items=[line("lunch", tortilla, 4, "piece")],
    )  # fmt: skip
    assert (
        await refused(
            engine, "confirm_planned", day=DAY.isoformat(), meal="lunch", key="conf-bad",
            adjustments=[{"product_id": tortilla, "pieces": 4}],
        )
        == "invalid_argument"
    )  # fmt: skip
    data = await ok(
        engine, "confirm_planned", day=DAY.isoformat(), meal="lunch", key="conf-tortillas",
        adjustments=[
            {"product_id": tortilla, "quantity": {"value": 126, "unit": "g"}, "pieces": 4}
        ],
    )  # fmt: skip
    entry = data["entries"][0]
    assert (entry["quantity"], entry["unit"], entry["pieces"]) == (126, "g", 4)
    assert entry["plan_item_id"] is not None
    assert entry["nutrients"]["kcal"] == pytest.approx(126 * TORTILLA_KCAL_PER_G)
    assert stock(engine, tortilla) == pytest.approx(6)
    assert data["state"]["unconfirmed_plan"] == []


async def test_a_correction_moves_whole_pieces_and_the_measured_weight_follows(
    engine: sa.Engine, ids: dict[str, int]
) -> None:
    tortilla = ids["tortilla"]
    await buy_ten(engine, tortilla)
    logged = await ok(
        engine, "log_intake", day=DAY.isoformat(), meal="lunch", key="log-tortillas",
        items=[tortillas(131, 4, tortilla)],
    )  # fmt: skip
    entry_id = logged["entries"][0]["id"]
    corrected = await ok(
        engine, "correct_entry", entry_id=entry_id, key="fix-tortillas",
        replacement=tortillas(95, 3, tortilla),
    )  # fmt: skip
    assert corrected["new_entry"]["pieces"] == 3
    assert stock(engine, tortilla) == pytest.approx(7)
    await ok(
        engine, "log_intake", day=DAY.isoformat(), meal="dinner", key="log-more",
        items=[tortillas(65, 2, tortilla)],
    )  # fmt: skip
    level = (await ok(engine, "get_inventory", product_ids=[tortilla]))["products"][0]
    assert level["stock"] == pytest.approx(5)
    assert level["piece_weight_g"] == 30
    # Only live entries: (95 + 65) / (3 + 2) = 32.0, the superseded 131 g left out.
    assert level["measured_piece_weight"] == {"grams_per_piece": 32.0, "pieces": 5, "entries": 2}
    egg = (await ok(engine, "get_inventory", product_ids=[ids["egg"]]))["products"][0]
    assert egg["measured_piece_weight"] is None


# Weight trend ----------------------------------------------------------------------------------


def weigh_ins(engine: sa.Engine, days: Mapping[date, tuple[float, float | None]]) -> None:
    with engine.begin() as conn:
        for day, (kg, fat) in days.items():
            conn.execute(
                sa.insert(t.body_measurement).values(
                    day=day,
                    measured_at=datetime.combine(day, datetime.min.time(), TZ),
                    weight_kg=kg,
                    fat_pct=fat,
                    counts_for_day=True,
                )
            )


TWO_WEEKS = [80.0, 80.4, None, 79.8, 80.2, 80.0, 79.6, 79.9, 79.5, None, 79.7, 79.3, 79.6, 79.1]


async def test_the_trend_averages_what_each_window_has(
    engine: sa.Engine, ids: dict[str, int]
) -> None:
    first = DAY - timedelta(13)
    days = {first + timedelta(i): (kg, 20.0) for i, kg in enumerate(TWO_WEEKS) if kg is not None}
    weigh_ins(engine, days)
    data = await ok(
        engine, "get_weight_trend", from_day=(DAY - timedelta(2)).isoformat(),
        to_day=DAY.isoformat(),
    )  # fmt: skip
    assert [d["day"] for d in data["days"]] == [(DAY - timedelta(i)).isoformat() for i in (2, 1, 0)]
    last = data["days"][-1]
    assert last["weigh_in"]["weight_kg"] == 79.1
    assert last["moving_average"]["weight_kg"] == {"mean": 79.52, "n": 6}  # 477.1 / 6
    assert last["moving_average"]["muscle_pct"] == {"mean": None, "n": 0}
    summary = data["summary"]
    assert summary["current"]["metrics"]["weight_kg"] == {"mean": 79.52, "n": 6}
    assert summary["previous"]["metrics"]["weight_kg"] == {"mean": 80.0, "n": 6}
    assert summary["difference"]["weight_kg"] == -0.48
    assert summary["difference"]["fat_pct"] == 0
    assert summary["weight_kg_per_week"] == -0.48  # the weight_average vector two_weeks_rate
    # 14 days of history: the estimator's 28-day slope is not there yet.
    assert data["smoothed"]["kg_per_week"] is None
    assert data["smoothed"]["weight_kg"] is not None


async def test_get_day_carries_the_seven_day_average(
    engine: sa.Engine, ids: dict[str, int]
) -> None:
    weigh_ins(engine, {DAY - timedelta(8): (82.0, None), DAY - timedelta(1): (80.0, 21.0)})
    weigh_ins(engine, {DAY: (81.0, None)})
    day = await ok(engine, "get_day", day=DAY.isoformat())
    average = day["moving_average"]
    assert average["from_day"] == (DAY - timedelta(6)).isoformat()
    assert average["metrics"]["weight_kg"] == {"mean": 80.5, "n": 2}  # day -8 is outside
    assert average["metrics"]["fat_pct"] == {"mean": 21.0, "n": 1}


async def test_bad_ranges_are_refused(engine: sa.Engine, ids: dict[str, int]) -> None:
    assert (
        await refused(
            engine, "get_weight_trend", from_day=DAY.isoformat(),
            to_day=(DAY - timedelta(1)).isoformat(),
        )
        == "invalid_argument"
    )  # fmt: skip
