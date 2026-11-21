"""The import against the synthetic workbooks (R4.6): the bare run lists every decision, and with
the overrides the report is clean and matches the committed one byte for byte (R4.3)."""

from pathlib import Path

from health_planner.importer.run import dry_run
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
    assert {"Huevo prueba", "Limón prueba", "Tilapia prueba", "Gelatina prueba"} <= pending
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
    report = tmp_path / "report.md"
    plan = dry_run(despensa, registro, HERE / "overrides_synthetic.toml", report)
    assert plan.clean, report.read_text()
    assert report.read_text() == (HERE / "expected_report.md").read_text()
    sets = plan.target_sets
    assert [s.effective_from.isoformat() for s in sets] == ["2026-08-13", "2026-08-16"]
    rest = sets[0].bounded["rest"]
    assert rest["protein_g_max"] == 192  # 35% of 2200 kcal / 4, below the 200 g ceiling
    assert {r.sheet_name: r.confirmed for r in plan.products}["Pastel prueba"] is False
    counting = [m for m in plan.measurements if m.day.isoformat() == "2026-08-16"]
    assert [(m.weight_kg, m.counts_for_day) for m in counting] == [(87.8, True), (88.1, False)]
    assert len([m for m in plan.measurements if m.day.isoformat() == "2026-08-17"]) == 1
