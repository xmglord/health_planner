"""Migrations against a database that already holds rows, as production does.

SQLite alters a table by rebuilding it (render_as_batch), and other tables point at `product`
and `intake_entry`. A migration must keep every row and leave no dangling foreign key.
"""

from datetime import UTC, datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config

ROOT = Path(__file__).resolve().parent.parent


def test_0003_and_0004_keep_rows_and_foreign_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = f"sqlite:///{tmp_path / 'old.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    config = Config(str(ROOT / "alembic.ini"))
    command.upgrade(config, "0002")
    engine = sa.create_engine(url)
    now = datetime(2026, 11, 16, 20, tzinfo=UTC)
    with engine.begin() as conn:
        conn.execute(sa.text("PRAGMA foreign_keys=ON"))
        conn.execute(
            sa.text(
                "INSERT INTO product (id, name, category, unit, basis_quantity, basis_unit, "
                "basis_state, kcal, source, status) VALUES "
                "(1, 'Egg', 'staple', 'g', 100, 'g', 'as_sold', 143, 'label', 'confirmed')"
            )
        )
        conn.execute(
            sa.text(
                "INSERT INTO plan_item (id, day, meal, product_id, quantity, unit) "
                "VALUES (1, '2026-11-16', 'lunch', 1, 120, 'g')"
            )
        )
        conn.execute(
            sa.text(
                "INSERT INTO intake_entry (id, day, meal, logged_at, product_id, quantity, unit, "
                "provenance, plan_item_id) VALUES (1, :day, 'lunch', :now, 1, 120, 'g', "
                "'weighed', 1)"
            ),
            {"day": "2026-11-16", "now": now.isoformat()},
        )
        conn.execute(
            sa.text(
                "INSERT INTO inventory_movement (product_id, kind, quantity, occurred_at, "
                "intake_entry_id) VALUES (1, 'consumption', -120, :now, 1)"
            ),
            {"now": now.isoformat()},
        )

    command.upgrade(config, "head")

    with engine.connect() as conn:
        assert conn.execute(sa.text("PRAGMA foreign_key_check")).all() == []
        assert conn.execute(sa.text("PRAGMA integrity_check")).scalar_one() == "ok"
        row = conn.execute(
            sa.text("SELECT name, kcal, corrects_id, correction_reason FROM product")
        ).one()
        assert tuple(row) == ("Egg", 143, None, None)
        entry = conn.execute(
            sa.text("SELECT product_id, plan_item_id, removed_at FROM intake_entry")
        ).one()
        assert tuple(entry) == (1, 1, None)
        line = conn.execute(sa.text("SELECT product_id, removed_at FROM plan_item")).one()
        assert tuple(line) == (1, None)
        assert conn.execute(sa.text("SELECT count(*) FROM inventory_movement")).scalar_one() == 1
    engine.dispose()


def test_downgrades_round_trip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every migration after the first can be undone and redone, so a bad deploy can roll back."""
    url = f"sqlite:///{tmp_path / 'trip.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    config = Config(str(ROOT / "alembic.ini"))
    command.upgrade(config, "head")
    command.downgrade(config, "0002")
    command.upgrade(config, "head")
    engine = sa.create_engine(url)
    with engine.connect() as conn:
        assert conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalar_one() == (
            "0008"
        )
        assert conn.execute(sa.text("PRAGMA integrity_check")).scalar_one() == "ok"
    engine.dispose()


def test_0007_admits_manual_sets_and_refuses_to_drop_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = f"sqlite:///{tmp_path / 'manual.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    config = Config(str(ROOT / "alembic.ini"))
    command.upgrade(config, "0006")
    engine = sa.create_engine(url)
    insert = sa.text("INSERT INTO target_set (effective_from, method) VALUES ('2027-03-06', :m)")
    with engine.begin() as conn, pytest.raises(sa.exc.IntegrityError):
        conn.execute(insert, {"m": "manual"})
    command.upgrade(config, "0007")
    with engine.begin() as conn:
        conn.execute(insert, {"m": "manual"})
    with pytest.raises(RuntimeError, match="manual target sets exist"):
        command.downgrade(config, "0006")
    with engine.connect() as conn:
        assert conn.execute(sa.text("SELECT count(*) FROM target_set")).scalar_one() == 1
    engine.dispose()


def test_0008_keeps_entries_and_refuses_to_drop_pieces(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = f"sqlite:///{tmp_path / 'pieces.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    config = Config(str(ROOT / "alembic.ini"))
    command.upgrade(config, "0007")
    engine = sa.create_engine(url)
    with engine.begin() as conn:
        conn.execute(
            sa.text(
                "INSERT INTO product (id, name, category, unit, basis_quantity, basis_unit, "
                "basis_state, kcal, source, status, piece_weight_g) VALUES "
                "(1, 'Tortilla', 'staple', 'piece', 100, 'g', 'as_sold', 218, 'label', "
                "'confirmed', 30)"
            )
        )
        conn.execute(
            sa.text(
                "INSERT INTO intake_entry (id, day, meal, logged_at, product_id, quantity, unit, "
                "provenance) VALUES (1, '2026-12-03', 'lunch', '2026-12-03 20:00:00', 1, 131, "
                "'g', 'weighed')"
            )
        )
    command.upgrade(config, "0008")
    with engine.begin() as conn:
        assert conn.execute(sa.text("SELECT pieces FROM intake_entry")).scalar_one() is None
        with pytest.raises(sa.exc.IntegrityError):
            conn.execute(sa.text("UPDATE intake_entry SET pieces = 0"))
    with engine.begin() as conn:
        conn.execute(sa.text("UPDATE intake_entry SET pieces = 4"))
    with pytest.raises(RuntimeError, match="entries record pieces"):
        command.downgrade(config, "0007")
    with engine.begin() as conn:
        conn.execute(sa.text("UPDATE intake_entry SET pieces = NULL"))
    command.downgrade(config, "0007")
    with engine.connect() as conn:
        assert conn.execute(sa.text("SELECT count(*) FROM intake_entry")).scalar_one() == 1
    engine.dispose()


def test_0006_stores_a_portion_basis_per_100(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A row on a 14 g basis is rescaled to 100 g and keeps its printed basis; 100 ml and a piece
    basis are left alone, and the downgrade restores the printed values."""
    url = f"sqlite:///{tmp_path / 'per100.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    config = Config(str(ROOT / "alembic.ini"))
    command.upgrade(config, "0005")
    engine = sa.create_engine(url)
    columns = (
        "INSERT INTO product (id, name, category, unit, basis_quantity, basis_unit, basis_state, "
        "kcal, fat_g, carbs_g, piece_weight_g, source, status) VALUES "
    )
    rows = (
        "(1, 'Marshmallows', 'one_off', 'g', 14, 'g', 'as_sold', 45, 0, 11, NULL, 'label', "
        "'confirmed')",
        "(2, 'Milk', 'staple', 'ml', 100, 'ml', 'as_sold', 47, 0.5, 5.1, NULL, 'label', "
        "'confirmed')",
        "(3, 'Egg', 'staple', 'piece', 1, 'piece', 'as_sold', 77, NULL, 0.5, 61, 'generic', "
        "'confirmed')",
    )
    with engine.begin() as conn:
        for row in rows:
            conn.execute(sa.text(columns + row))
    command.upgrade(config, "head")
    query = sa.text(
        "SELECT basis_quantity, kcal, fat_g, carbs_g, printed_basis_quantity, printed_basis_unit "
        "FROM product ORDER BY id"
    )
    with engine.connect() as conn:
        got = conn.execute(query).all()
    assert got[0][0] == 100
    assert got[0][1:4] == pytest.approx((45 * 100 / 14, 0, 11 * 100 / 14))
    assert got[0][4:] == (14, "g")
    assert tuple(got[1]) == (100, 47, 0.5, 5.1, None, None)
    assert tuple(got[2]) == (1, 77, None, 0.5, None, None)
    command.downgrade(config, "0005")
    with engine.connect() as conn:
        back = conn.execute(sa.text("SELECT basis_quantity, kcal, carbs_g FROM product")).first()
    assert back is not None
    assert tuple(back) == pytest.approx((14, 45, 11))
    engine.dispose()
