"""The import against the synthetic workbooks (R4.6): the bare run lists every decision, and with
the overrides the report is clean and matches the committed one byte for byte (R4.3)."""

import csv
import shutil
from datetime import UTC, date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import sqlalchemy as sa

from health_planner.__main__ import main
from health_planner.db import schema as t
from health_planner.importer import recount
from health_planner.importer.apply import Applied, ApplyError, apply, domain_rows
from health_planner.importer.products import ProductRecord, _without_brand
from health_planner.importer.run import Plan, dry_run
from health_planner.service.day_view import day_view
from tests.import_data.make_workbooks import write

HERE = Path(__file__).resolve().parent / "import_data"


def test_without_overrides_every_decision_is_listed(tmp_path: Path) -> None:
    despensa, registro = write(tmp_path)
    plan = dry_run(despensa, registro, None, tmp_path / "report.md")
    assert not plan.clean
    pending = {
        line.subject
        for group in plan.sections.values()
        for line in group
        if line.action == "needs_decision"
    }
    assert {"Huevo prueba", "Limón prueba", "Tilapia prueba", "Gelatina prueba",
            "Gelatina leche prueba"} <= pending  # fmt: skip
    assert {"2026-08-16", "2026-08-17"} <= pending  # weights in notes (D18), both forms
    assert "target set" in pending  # the protein ceiling


def test_an_unusable_decision_is_still_a_decision(tmp_path: Path) -> None:
    despensa, registro = write(tmp_path)
    overrides = (
        (HERE / "overrides_synthetic.toml")
        .read_text()
        .replace("yield_ratio = 6.25", "yield_ratio = 0")
    )
    path = tmp_path / "overrides.toml"
    path.write_text(overrides)
    plan = dry_run(despensa, registro, path, tmp_path / "report.md")
    assert not plan.clean
    gelatina = next(
        line for line in plan.sections["Products (Despensa, Productos)"]
        if line.subject == "Gelatina prueba"
    )  # fmt: skip
    assert any("yield_ratio must be a positive number" in d for d in gelatina.decisions)


def test_with_the_overrides_the_report_is_clean_and_stable(tmp_path: Path) -> None:
    despensa, registro = write(tmp_path)
    report, counts = tmp_path / "report.md", tmp_path / "recount.csv"
    shutil.copy(HERE / "recount_synthetic.csv", counts)  # the dry run rewrites it
    plan = dry_run(despensa, registro, HERE / "overrides_synthetic.toml", report, counts)
    assert plan.clean, report.read_text()
    assert plan.recount.ready
    assert report.read_text() == (HERE / "expected_report.md").read_text()
    assert counts.read_text() == (HERE / "recount_synthetic.csv").read_text()
    sets = plan.target_sets
    assert [s.effective_from.isoformat() for s in sets] == ["2026-08-13", "2026-08-16"]
    rest = sets[0].bounded["rest"]
    assert rest["protein_g_max"] == 192  # 35% of 2200 kcal / 4, below the 200 g ceiling
    assert {r.sheet_name: r.confirmed for r in plan.products}["Pastel prueba"] is False
    assert _product(plan, "Limón prueba").columns["brand"] == "Marca E"
    counting = [m for m in plan.measurements if m.day.isoformat() == "2026-08-16"]
    assert [(m.weight_kg, m.counts_for_day) for m in counting] == [(87.8, True), (88.1, False)]
    assert len([m for m in plan.measurements if m.day.isoformat() == "2026-08-17"]) == 1


@pytest.mark.parametrize(
    ("name", "brands", "out"),
    [
        ("Tocino Chimex", ("Chimex",), "Tocino"),
        ("Pan casero Horno Santa Ana", ("Horno Santa Ana", "Horno de Santa Ana"),
         "Pan casero"),
        ("Bollos Horno de Santa Ana", ("Horno Santa Ana", "Horno de Santa Ana"),
         "Bollos"),
        ("Palomitas Act II extra mantequilla", ("Act II",), "Palomitas extra mantequilla"),
        ("Buenatole vainilla", ("Buenatole",), "Buenatole vainilla"),  # the brand is the name
        ("Galletas Saladitas", ("Gamesa",), "Galletas Saladitas"),
        ("Pan", (None,), "Pan"),
    ],
)  # fmt: skip
def test_a_name_drops_the_brand_it_repeats(name: str, brands: tuple[str], out: str) -> None:
    assert _without_brand(name, *brands) == out


def _product(plan: Plan, name: str) -> ProductRecord:
    return next(r for r in plan.products if r.sheet_name == name)


def test_a_label_prepared_with_a_liquid_becomes_the_package_alone(tmp_path: Path) -> None:
    despensa, registro = write(tmp_path)
    plan = dry_run(despensa, registro, HERE / "overrides_synthetic.toml", tmp_path / "r.md")
    cols = _product(plan, "Gelatina leche prueba").columns
    # The batch is 20 + 980 = 1000 g; the label gives 400 kcal and 40 g of protein for it.
    assert cols["kcal"] == pytest.approx(400 - 980 * 0.34)
    assert cols["protein_g"] == pytest.approx(40 - 980 * 0.0337)
    assert cols["carbs_g"] is None  # blank on the label, still unknown (D12)
    assert (cols["basis_quantity"], cols["basis_unit"]) == (20, "g")
    assert (cols["basis_state"], cols["yield_ratio"]) == ("as_sold", None)
    assert cols["source"] == "estimated"


def test_a_liquid_the_label_cannot_hold_is_a_decision(tmp_path: Path) -> None:
    despensa, registro = write(tmp_path)
    path = tmp_path / "overrides.toml"
    path.write_text(
        (HERE / "overrides_synthetic.toml").read_text().replace("kcal = 34,", "kcal = 50,")
    )
    plan = dry_run(despensa, registro, path, tmp_path / "r.md")
    line = next(
        line for line in plan.sections["Products (Despensa, Productos)"]
        if line.subject == "Gelatina leche prueba"
    )  # fmt: skip
    assert any("the label cannot include" in d for d in line.decisions)


# The recount list (R4.7) and --apply (R4.2).

CUTOVER = date(2026, 8, 19)
NOW = datetime(2026, 8, 19, 9, 0, tzinfo=UTC)
TZ = ZoneInfo("America/Mexico_City")
CUTOFF = time(4, 0)
COUNTS = {  # sheet name -> (count, unit)
    "Leche prueba": ("1", "package"),
    "Huevo prueba": ("10", "piece"),
    "Pan prueba": ("0", "g"),
    "Tilapia prueba": ("400", "g"),
}


def _fill(path: Path, counts: dict[str, tuple[str, str]]) -> None:
    with path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        if row["product"] in counts:
            row["count"], row["count_unit"] = counts[row["product"]]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=recount.COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _counted(tmp_path: Path, counts: dict[str, tuple[str, str]] = COUNTS) -> Plan:
    despensa, registro = write(tmp_path)
    overrides, report, csv_path = (
        HERE / "overrides_synthetic.toml",
        tmp_path / "r.md",
        tmp_path / "c.csv",
    )
    dry_run(despensa, registro, overrides, report, csv_path)
    _fill(csv_path, counts)
    return dry_run(despensa, registro, overrides, report, csv_path)


def _rows(engine: sa.Engine) -> dict[str, int]:
    with engine.connect() as conn:
        return domain_rows(conn)


def test_the_dry_run_writes_the_recount_list(tmp_path: Path) -> None:
    despensa, registro = write(tmp_path)
    path = tmp_path / "recount.csv"
    plan = dry_run(despensa, registro, HERE / "overrides_synthetic.toml", tmp_path / "r.md", path)
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    assert [r["product"] for r in rows] == [r.sheet_name for r in plan.products]
    by = {r["product"]: r for r in rows}
    assert by["Huevo prueba"]["unit"] == "piece"
    assert by["Huevo prueba"]["piece_weight_g"] == "61"
    assert by["Pan prueba"]["sheet"] == "300 g (Medio paquete); 610 g (Paquete cerrado)"
    assert all(r["count"] == "" for r in rows)
    status = {e.product: e.status for e in plan.recount.entries}
    # Blank is zero, unless the sheet shows stock (R4.7).
    assert status["Camarón prueba Marca B"] == "zero"
    assert {k for k, v in status.items() if v == "missing"} == {
        "Leche prueba",
        "Huevo prueba",
        "Pan prueba",
    }
    assert not plan.recount.ready
    assert plan.recount.unmatched_sheet_rows == ["Arroz prueba"]


def test_a_later_dry_run_keeps_the_counts(tmp_path: Path) -> None:
    plan = _counted(tmp_path)
    assert plan.recount.ready
    stock = {e.product: (e.status, e.stock) for e in plan.recount.entries}
    assert stock["Leche prueba"] == ("counted", 1000.0)  # one package of 1000 ml
    assert stock["Huevo prueba"] == ("counted", 10.0)
    assert stock["Pan prueba"] == ("counted", 0.0)  # counted zero settles a sheet with stock
    assert stock["Camarón prueba Marca B"] == ("zero", 0.0)
    rows = {r["product"]: r for r in csv.DictReader((tmp_path / "c.csv").open(encoding="utf-8"))}
    assert (rows["Leche prueba"]["count"], rows["Leche prueba"]["count_unit"]) == ("1", "package")


def test_a_count_that_does_not_convert_blocks(tmp_path: Path) -> None:
    plan = _counted(tmp_path, COUNTS | {"Pan prueba": ("2", "piece"), "Leche prueba": ("x", "ml")})
    status = {e.product: e.status for e in plan.recount.entries}
    assert status["Pan prueba"] == "invalid"  # no piece weight
    assert status["Leche prueba"] == "invalid"
    assert not plan.recount.ready


def test_a_count_for_a_product_not_imported_stays_and_blocks(tmp_path: Path) -> None:
    despensa, registro = write(tmp_path)
    overrides, path = HERE / "overrides_synthetic.toml", tmp_path / "c.csv"
    dry_run(despensa, registro, overrides, tmp_path / "r.md", path)
    with path.open("a", encoding="utf-8") as f:
        f.write("Arroz prueba,,,,,,500,g\n")
    plan = dry_run(despensa, registro, overrides, tmp_path / "r.md", path)
    assert plan.recount.entries[-1].status == "not_imported"
    assert "Arroz prueba" in path.read_text()
    assert not plan.recount.ready


def test_apply_writes_everything(tmp_path: Path, engine: sa.Engine) -> None:
    plan = _counted(tmp_path)
    done = apply(engine, plan, plan.recount, CUTOVER, TZ, CUTOFF, NOW)
    assert done == Applied(9, 8, 6, 2, 5, 3)  # the blank row dropped, Pastel kept proposed
    assert _rows(engine) == {
        "product": 9,
        "day": 6,
        "legacy_daily_summary": 6,
        "target_set": 2,
        "target_by_day_type": 7,  # 3 types, then 4 with strength_cardio
        "body_measurement": 5,
        "inventory_movement": 3,
    }
    with engine.connect() as conn:
        p = t.product
        status = dict(conn.execute(sa.select(p.c.name, p.c.status)).all())
        assert status["Pastel prueba"] == "proposed"
        assert status["Huevo prueba"] == "confirmed"
        moves = conn.execute(
            sa.select(p.c.name, t.inventory_movement.c.kind, t.inventory_movement.c.quantity,
                      t.inventory_movement.c.occurred_at)
            .join(p, p.c.id == t.inventory_movement.c.product_id)
        ).all()  # fmt: skip
        assert {(m.name, m.kind, m.quantity) for m in moves} == {
            ("Leche prueba", "opening_balance", 1000.0),
            ("Huevo prueba", "opening_balance", 10.0),
            ("Tilapia prueba", "opening_balance", 400.0),
        }
        opening = datetime.combine(CUTOVER, CUTOFF, tzinfo=TZ).astimezone(UTC)
        assert {m.occurred_at.replace(tzinfo=UTC) for m in moves} == {opening}
        days = conn.execute(sa.select(t.day).order_by(t.day.c.date)).all()
        assert all(d.planned_type is None and d.closed_at is not None for d in days)
        assert [d.date for d in days if d.flag_atypical] == [date(2026, 8, 15)]
        weigh = conn.execute(sa.select(t.body_measurement)).all()
        assert all(m.measured_at is None for m in weigh)


def test_an_imported_day_shows_its_legacy_summary(tmp_path: Path, engine: sa.Engine) -> None:
    plan = _counted(tmp_path)
    apply(engine, plan, plan.recount, CUTOVER, TZ, CUTOFF, NOW)
    with engine.connect() as conn:
        view = day_view(conn, date(2026, 8, 14))
        after = day_view(conn, CUTOVER)
    assert view.legacy_summary is not None
    assert (view.legacy_summary.kcal, view.legacy_summary.protein_g) == (2468, 174)
    assert view.totals["kcal"].value == 0  # entries only: the summary is not mixed in (D9)
    assert view.remaining.model_dump() == {
        "kcal": None,
        "protein_g": None,
        "protein_g_to_max": None,
    }
    assert view.target is not None
    assert view.target.kcal == 2600
    assert after.legacy_summary is None  # a backend day


def test_apply_refuses_a_database_with_domain_rows(tmp_path: Path, engine: sa.Engine) -> None:
    plan = _counted(tmp_path)
    with engine.begin() as conn:
        conn.execute(sa.insert(t.day).values(date=date(2026, 12, 31)))
    with pytest.raises(ApplyError, match="day 1"):
        apply(engine, plan, plan.recount, CUTOVER, TZ, CUTOFF, NOW)
    assert _rows(engine) == {"day": 1}


def test_apply_ignores_the_oauth_tokens_and_runs_once(tmp_path: Path, engine: sa.Engine) -> None:
    plan = _counted(tmp_path)
    with engine.begin() as conn:
        conn.execute(
            sa.insert(t.oauth_token).values(
                token_hash="h",  # noqa: S106 - a test value
                kind="refresh", client_id="c", scopes=[], resource="r",
                family="f", expires_at=0,
            )
        )  # fmt: skip
    apply(engine, plan, plan.recount, CUTOVER, TZ, CUTOFF, NOW)
    before = _rows(engine)
    with pytest.raises(ApplyError, match="already holds domain rows"):
        apply(engine, plan, plan.recount, CUTOVER, TZ, CUTOFF, NOW)
    assert _rows(engine) == before


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ("recount", "recount has blank"),
        ("cutover", "must come after the last imported day"),
        ("decision", "needs_decision"),
    ],
)
def test_apply_refuses_before_writing(
    tmp_path: Path, engine: sa.Engine, change: str, message: str
) -> None:
    if change == "recount":
        plan = _counted(tmp_path, {})
    elif change == "decision":
        despensa, registro = write(tmp_path)
        plan = dry_run(despensa, registro, None, tmp_path / "r.md", tmp_path / "c.csv")
    else:
        plan = _counted(tmp_path)
    cutover = date(2026, 8, 18) if change == "cutover" else CUTOVER
    with pytest.raises(ApplyError, match=message):
        apply(engine, plan, plan.recount, cutover, TZ, CUTOFF, NOW)
    assert _rows(engine) == {}


def test_apply_is_one_transaction(tmp_path: Path, engine: sa.Engine) -> None:
    plan = _counted(tmp_path)
    plan.recount.entries[0].product = "no such product"  # fails at the opening balances, last
    with pytest.raises(KeyError):
        apply(engine, plan, plan.recount, CUTOVER, TZ, CUTOFF, NOW)
    assert _rows(engine) == {}


def test_the_command_applies_to_database_url(tmp_path: Path, engine: sa.Engine) -> None:
    despensa, registro = write(tmp_path)
    args = ["hp", "import", str(despensa), str(registro), str(HERE / "overrides_synthetic.toml"),
            "--report", str(tmp_path / "r.md"), "--recount", str(tmp_path / "c.csv")]  # fmt: skip
    assert main(args) == 1  # the recount is not filled in yet
    _fill(tmp_path / "c.csv", COUNTS)
    assert main([*args, "--apply", "--cutover", "2026-08-19"]) == 0
    assert _rows(engine)["product"] == 9
    assert main([*args, "--apply", "--cutover", "2026-08-19"]) == 1  # it runs once
