"""Manual target sets: a temporary protein block's protein and the set that restores it (2026-12-02)."""

from datetime import UTC, date, datetime

import pytest
import sqlalchemy as sa

from health_planner.__main__ import targets_command
from health_planner.db import schema as t
from health_planner.domain.errors import DomainError
from health_planner.domain.targets import manual_protein
from health_planner.service import targets
from health_planner.service.day_view import target_for

NOW = datetime(2026, 12, 2, 18, tzinfo=UTC)  # 12:00 in Mexico City
TODAY = date(2026, 12, 2)
BLOCK = date(2027, 3, 6)
CURRENT: dict[str, dict[str, float | None]] = {
    "strength": {"kcal": 2450.0, "protein_g": 170.0, "protein_g_max": 200.0, "fat_g_min": 54.0},
    "cardio": {"kcal": 2350.0, "protein_g": 170.0, "protein_g_max": 200.0, "fat_g_min": 52.0},
    "rest": {"kcal": 2000.0, "protein_g": 170.0, "protein_g_max": 175.0, "fat_g_min": 44.0},
}


def seed(conn: sa.Connection) -> None:
    set_id = conn.execute(
        sa.insert(t.target_set).values(effective_from=date(2026, 11, 1), method="imported")
    ).inserted_primary_key
    assert set_id is not None
    for day_type, values in CURRENT.items():
        conn.execute(
            sa.insert(t.target_by_day_type).values(
                target_set_id=set_id[0], day_type=day_type, **values
            )
        )
    for day, weight in [(date(2026, 12, 1), 80.0), (TODAY, 80.0)]:
        conn.execute(
            sa.insert(t.body_measurement).values(day=day, weight_kg=weight, counts_for_day=True)
        )
    # A weigh-in that does not count for its day stays out of the trend.
    conn.execute(sa.insert(t.body_measurement).values(day=TODAY, weight_kg=90.0))


def test_manual_protein_leaves_the_range_but_not_r5_23() -> None:
    result = manual_protein(CURRENT, 2.4, 80.0)
    assert result["protein_g"] == 192
    after = result["targets"]
    assert after["strength"]["protein_g"] == 192
    assert after["strength"]["protein_g_max"] == 200
    # Rest is bounded by 35% of 2,000 kcal: 175.
    assert after["rest"]["protein_g"] == 175
    assert after["rest"]["protein_g_max"] == 175
    assert after["strength"]["kcal"] == 2450
    assert after["strength"]["fat_g_min"] == 54
    assert result["adjustments"] == ["protein_bounded"]


def test_manual_protein_bounds_the_ceiling_by_weight() -> None:
    # At 76 kg, 2.5 g/kg is 190 g: below the 200 g ceiling.
    after = manual_protein(CURRENT, 2.5, 76.0)
    assert after["targets"]["strength"]["protein_g_max"] == 190
    assert "protein_max_bounded" in after["adjustments"]


@pytest.mark.parametrize("per_kg", [1.5, 2.6])
def test_manual_protein_refuses_outside_its_bounds(per_kg: float) -> None:
    with pytest.raises(DomainError) as e:
        manual_protein(CURRENT, per_kg, 80.0)
    assert e.value.code == "out_of_range"


def test_protein_then_restore_resolve_by_day(engine: sa.Engine) -> None:
    with engine.begin() as conn:
        seed(conn)
        planned = targets.plan_protein(conn, BLOCK, 2.4, TODAY)
        assert planned["inputs"]["trend_weight_kg"] == 80.0
        targets.write_set(conn, BLOCK, planned, "temporary block", NOW)
        end = date(2027, 4, 4)
        restore = targets.plan_restore(conn, end, date(2027, 3, 5), TODAY)
        targets.write_set(conn, end, restore, "block ends", NOW)
    with engine.connect() as conn:
        day_before = target_for(conn, date(2027, 3, 5), "strength")
        during = target_for(conn, date(2027, 3, 10), "strength")
        after = target_for(conn, end, "strength")
        rest_during = target_for(conn, date(2027, 3, 10), "rest")
        inputs = conn.execute(
            sa.select(t.target_set.c.inputs).where(t.target_set.c.method == "manual")
        ).scalars()
        reasons = [i["reason"] for i in inputs]
    assert day_before is not None
    assert day_before.protein_g == 170
    assert during is not None
    assert during.protein_g == 192
    assert after is not None
    assert after.protein_g == 170
    assert rest_during is not None
    assert rest_during.protein_g == 175
    assert reasons == ["temporary block", "block ends"]


def test_refuses_today_or_earlier(engine: sa.Engine) -> None:
    with engine.begin() as conn:
        seed(conn)
        with pytest.raises(DomainError):
            targets.plan_protein(conn, TODAY, 2.4, TODAY)
        with pytest.raises(DomainError):
            targets.plan_restore(conn, BLOCK, BLOCK, TODAY)


def test_cli_dry_run_writes_nothing_and_apply_writes(
    engine: sa.Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    with engine.begin() as conn:
        seed(conn)
    args = ["protein", "--from", "2027-03-06", "--per-kg", "2.4", "--reason", "temporary block"]
    assert targets_command(args, NOW) == 0
    assert "dry run" in capsys.readouterr().out
    count = sa.select(sa.func.count()).select_from(t.target_set)
    with engine.connect() as conn:
        assert conn.execute(count).scalar_one() == 1
    assert targets_command([*args, "--apply"], NOW) == 0
    assert "strength: protein 170.0 -> 192" in capsys.readouterr().out
    with engine.connect() as conn:
        assert conn.execute(count).scalar_one() == 2
    assert targets_command([*args[:-2], "--reason", " ", "--apply"], NOW) == 1
