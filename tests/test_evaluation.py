"""The evaluation's labelled days (requirements §6, slice 7a): the label format, the seed cut at
the labelled day, and its writes replayed through the tools at their turn's time."""

from datetime import date
from pathlib import Path

import pytest
import sqlalchemy as sa

from evaluation.check import CUTOFF, TIME_ZONE, main, settings_for
from evaluation.labels import LabelError, load
from evaluation.replay import replay
from evaluation.seed import seed
from health_planner.db import schema as t
from health_planner.importer.run import Plan, plan
from health_planner.service.day_view import day_view
from health_planner.service.writes import stock
from tests.import_data.make_workbooks import write

HERE = Path(__file__).resolve().parent
LABEL = HERE / "eval_data" / "day_synthetic.toml"
OVERRIDES = HERE / "import_data" / "overrides_synthetic.toml"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def import_plan(tmp_path: Path) -> Plan:
    despensa, registro = write(tmp_path)
    return plan(despensa, registro, OVERRIDES)


def test_the_seed_is_the_import_cut_at_the_day(engine: sa.Engine, import_plan: Plan) -> None:
    label = load(LABEL, TIME_ZONE, CUTOFF)
    ids = seed(engine, import_plan, label, TIME_ZONE, CUTOFF)
    assert "Pastel prueba" not in ids  # first seen that day
    with engine.connect() as conn:
        days = [r.date for r in conn.execute(sa.select(t.day).order_by(t.day.c.date))]
        assert days == [date(2026, 8, d) for d in (13, 14, 15, 16)]
        weighed = {r.day for r in conn.execute(sa.select(t.body_measurement))}
        assert max(weighed) == date(2026, 8, 16)  # the day's own weigh-in is a turn
        sets = [r.effective_from for r in conn.execute(sa.select(t.target_set))]
        assert sets == [date(2026, 8, 13), date(2026, 8, 16)]
        assert stock(conn, ids["Huevo prueba"]) == 12
        assert stock(conn, ids["Leche prueba"]) == 250  # not stated: what the plan needs
        view = day_view(conn, label.day)
    assert view.legacy_summary is None
    assert not view.closed
    assert view.entries == []


@pytest.mark.anyio
async def test_the_labelled_writes_replay_at_their_time(
    engine: sa.Engine, import_plan: Plan
) -> None:
    label = load(LABEL, TIME_ZONE, CUTOFF)
    ids = seed(engine, import_plan, label, TIME_ZONE, CUTOFF)
    await replay(engine, settings_for(str(engine.url)), label, ids)
    with engine.connect() as conn:
        view = day_view(conn, label.day)
        eggs = stock(conn, ids["Huevo prueba"])
    assert {e.name for e in view.entries} == {"Huevo prueba", "Leche prueba"}
    assert [w.weight_kg for w in view.weigh_ins] == [88.0]
    assert eggs == 12 - 4 - 2  # the breakfast, then the stock-out after midnight
    # get_day gives what is planned, computed, and the change since the last weigh-in.
    assert view.planned_by_meal["breakfast"]["kcal"] is not None
    assert all(line.nutrients is not None for line in view.plan)
    assert view.previous_weigh_in is not None
    assert view.previous_weigh_in.day == date(2026, 8, 16)
    assert view.previous_weigh_in.weight_kg == 87.8  # the one that counted that day
    assert view.change_since_previous == {
        "weight_kg": 0.2,
        "fat_pct": None,
        "muscle_pct": None,
        "visceral_fat": None,
    }


@pytest.mark.anyio
async def test_only_the_chosen_turns_replay(engine: sa.Engine, import_plan: Plan) -> None:
    label = load(LABEL, TIME_ZONE, CUTOFF)
    ids = seed(engine, import_plan, label, TIME_ZONE, CUTOFF)
    await replay(engine, settings_for(str(engine.url)), label, ids, turns=[1])
    with engine.connect() as conn:
        view = day_view(conn, label.day)
    assert view.entries == []
    assert len(view.unconfirmed_plan) == 2  # the setup's plan, still pending


def test_a_turn_after_midnight_stays_on_its_day() -> None:
    label = load(LABEL, TIME_ZONE, CUTOFF)
    last = label.turns[-1]
    assert last.at.date() == date(2026, 8, 18)
    assert last.id == "2026-08-17/5"
    assert [len(turn.writes) for turn in label.turns] == [1, 1, 0, 0, 1]
    assert label.turns[3].reads == {"get_day"}
    assert [w.tool for w in label.turns[1].alternatives[0]] == ["log_intake"]


@pytest.mark.anyio
async def test_an_alternative_replays_in_place_of_the_turn(
    engine: sa.Engine, import_plan: Plan
) -> None:
    label = load(LABEL, TIME_ZONE, CUTOFF)
    ids = seed(engine, import_plan, label, TIME_ZONE, CUTOFF)
    await replay(engine, settings_for(str(engine.url)), label, ids, [1, 2],
                 (2, label.turns[1].alternatives[0]))  # fmt: skip
    with engine.connect() as conn:
        view = day_view(conn, label.day)
    assert {e.name for e in view.entries} == {"Huevo prueba", "Leche prueba"}
    assert len(view.unconfirmed_plan) == 2  # logged, so the plan stays pending


PROPOSED_LATER = """
[[turns]]
at = "02:00"
message = "Compré un pastel, esta es la etiqueta"
[[turns.writes]]
tool = "propose_product"
[turns.writes.args]
source = "label"
[turns.writes.args.fields]
name = "Pastel prueba"
category = "occasional"
unit = "g"
basis_quantity = 100
basis_unit = "g"
kcal = 380
protein_g = 5

[[turns.alternatives]]  # the cake as an estimated free item: nothing for `then` to confirm
[[turns.alternatives.writes]]
tool = "log_intake"
[turns.alternatives.writes.args]
meal = "dinner"
[[turns.alternatives.writes.args.items]]
name = "Pastel"
quantity = { value = 80, unit = "g" }
provenance = "estimated_photo"
confidence = 0.7
nutrients = { kcal = 300 }
[[turns.then]]  # the user's yes, which the chat lacks: replayed, never scored
tool = "confirm_product"
args = { product_id = "Pastel prueba" }

[[turns]]
at = "02:05"
message = "Me comí 80 g"
[[turns.writes]]
tool = "log_intake"
args = { meal = "dinner", items = [
  { product_id = "Pastel prueba", quantity = { value = 80, unit = "g" }, provenance = "weighed" },
] }
"""


@pytest.mark.anyio
async def test_a_proposed_product_is_named_later_and_then_confirms_it(
    engine: sa.Engine, import_plan: Plan, tmp_path: Path
) -> None:
    path = tmp_path / "day.toml"
    path.write_text(LABEL.read_text(encoding="utf-8") + PROPOSED_LATER, encoding="utf-8")
    label = load(path, TIME_ZONE, CUTOFF)
    ids = seed(engine, import_plan, label, TIME_ZONE, CUTOFF)
    assert "Pastel prueba" not in ids
    await replay(engine, settings_for(str(engine.url)), label, ids)
    assert "Pastel prueba" in ids
    assert ids["proposed Pastel prueba"] == ids["Pastel prueba"]
    with engine.connect() as conn:
        view = day_view(conn, label.day)
    assert "Pastel prueba" in {e.name for e in view.entries}  # confirmed by `then`
    assert [w.tool for w in label.turns[-2].writes] == ["propose_product"]  # what is scored
    assert [w.tool for w in label.turns[-2].then] == ["confirm_product"]
    # The alternative replays without `then`: the yes answers the first reading.
    engine.dispose()
    with engine.begin() as conn:
        for table in reversed(t.metadata.sorted_tables):
            if table.name != "alembic_version":
                conn.execute(table.delete())
    ids = seed(engine, import_plan, label, TIME_ZONE, CUTOFF)
    n = len(label.turns) - 1
    await replay(engine, settings_for(str(engine.url)), label, ids, list(range(1, n + 1)),
                 (n, label.turns[n - 1].alternatives[0]))  # fmt: skip
    assert "Pastel prueba" not in ids


SECOND_WEIGH_IN = """
[[turns]]
at = "02:10"
message = "Me volví a pesar después del baño: 87.6 kg, esa es la buena"
[[turns.writes]]
tool = "log_body_measurement"
args = { weight_kg = 87.6 }
[[turns.writes]]
tool = "update_day"
args = { counting_weigh_in = "weigh-in 02:10" }
"""


@pytest.mark.anyio
async def test_a_weigh_in_is_named_by_its_turn_time(
    engine: sa.Engine, import_plan: Plan, tmp_path: Path
) -> None:
    path = tmp_path / "day.toml"
    path.write_text(LABEL.read_text(encoding="utf-8") + SECOND_WEIGH_IN, encoding="utf-8")
    label = load(path, TIME_ZONE, CUTOFF)
    ids = seed(engine, import_plan, label, TIME_ZONE, CUTOFF)
    await replay(engine, settings_for(str(engine.url)), label, ids)
    with engine.connect() as conn:
        view = day_view(conn, label.day)
    counting = [w.weight_kg for w in view.weigh_ins if w.counts_for_day]
    assert counting == [87.6]  # the second, chosen by the user, not the first of the day


LOST_PRODUCT = """
[[products_before]]  # on hand that day, deleted from the sheet since
source = "label"
[products_before.fields]
name = "Queso perdido"
category = "staple"
unit = "g"
basis_quantity = 100
basis_unit = "g"
kcal = 355
protein_g = 18

[stock_before]
"Queso perdido" = { value = 201, unit = "g" }"""


def test_a_product_lost_from_the_sheets_is_seeded_from_the_label(
    engine: sa.Engine, import_plan: Plan, tmp_path: Path
) -> None:
    head, rest = LABEL.read_text(encoding="utf-8").split("[stock_before]", 1)
    path = tmp_path / "day.toml"
    path.write_text(head + LOST_PRODUCT + rest, encoding="utf-8")
    label = load(path, TIME_ZONE, CUTOFF)
    ids = seed(engine, import_plan, label, TIME_ZONE, CUTOFF)
    with engine.connect() as conn:
        row = conn.execute(sa.select(t.product).where(t.product.c.id == ids["Queso perdido"])).one()
        assert (row.status, row.kcal, stock(conn, row.id)) == ("confirmed", 355, 201)


def test_a_product_before_cannot_shadow_an_imported_one(tmp_path: Path) -> None:
    head, rest = LABEL.read_text(encoding="utf-8").split("[stock_before]", 1)
    path = tmp_path / "day.toml"
    lost = LOST_PRODUCT.split("[stock_before]")[0].replace("Queso perdido", "Huevo prueba")
    path.write_text(head + lost + "[stock_before]" + rest, encoding="utf-8")
    despensa, registro = write(tmp_path / "wb")
    assert main([str(despensa), str(registro), str(OVERRIDES), str(path)]) == 1


CORRECTED = """
[[turns]]
at = "02:20"
message = "Me comí un pastelito, como 300 kcal"
[[turns.writes]]
tool = "log_intake"
[turns.writes.args]
meal = "dinner"
[[turns.writes.args.items]]
name = "Pastelito"
quantity = { value = 80, unit = "g" }
provenance = "estimated_description"
confidence = 0.7
nutrients = { kcal = 300 }

[[turns]]
at = "02:25"
message = "Era más chico, como 200 kcal"
[[turns.writes]]
tool = "correct_entry"
[turns.writes.args]
entry_id = "entry Pastelito"
[turns.writes.args.replacement]
name = "Pastelito"
quantity = { value = 55, unit = "g" }
provenance = "estimated_description"
confidence = 0.7
nutrients = { kcal = 200 }
"""


@pytest.mark.anyio
async def test_an_entry_is_named_for_its_correction(
    engine: sa.Engine, import_plan: Plan, tmp_path: Path
) -> None:
    path = tmp_path / "day.toml"
    path.write_text(LABEL.read_text(encoding="utf-8") + CORRECTED, encoding="utf-8")
    label = load(path, TIME_ZONE, CUTOFF)
    ids = seed(engine, import_plan, label, TIME_ZONE, CUTOFF)
    await replay(engine, settings_for(str(engine.url)), label, ids)
    with engine.connect() as conn:
        view = day_view(conn, label.day)
    assert [e.nutrients["kcal"] for e in view.entries if e.name == "Pastelito"] == [200]


@pytest.mark.anyio
async def test_an_entry_written_by_the_setup_is_named(
    engine: sa.Engine, import_plan: Plan, tmp_path: Path
) -> None:
    text = LABEL.read_text(encoding="utf-8")
    setup = text.index("[[setup]]")
    path = tmp_path / "day.toml"
    path.write_text(text[:setup] + """[[setup]]
tool = "log_intake"
[setup.args]
day = "2026-08-16"
meal = "dinner"
[[setup.args.items]]
name = "Pan de anoche"
quantity = { value = 60, unit = "g" }
provenance = "estimated_description"
confidence = 0.7
nutrients = { kcal = 160 }

""" + text[setup:] + """
[[turns]]
at = "02:30"
message = "Ayer no me comí ese pan de la cena"
[[turns.writes]]
tool = "correct_entry"
args = { entry_id = "entry Pan de anoche", remove = true }
""", encoding="utf-8")  # fmt: skip
    label = load(path, TIME_ZONE, CUTOFF)
    ids = seed(engine, import_plan, label, TIME_ZONE, CUTOFF)
    await replay(engine, settings_for(str(engine.url)), label, ids)
    with engine.connect() as conn:
        view = day_view(conn, date(2026, 8, 16))
    assert view.entries == []  # the setup's entry, removed by the later turn


def test_a_recount_can_be_zero(engine: sa.Engine, import_plan: Plan) -> None:
    from health_planner.api.models import CountIn
    from health_planner.service.inventory import recount

    label = load(LABEL, TIME_ZONE, CUTOFF)
    ids = seed(engine, import_plan, label, TIME_ZONE, CUTOFF)
    with engine.begin() as conn:
        result = recount(
            conn,
            ids["Huevo prueba"],
            CountIn(value=0, unit="piece"),
            label.start(TIME_ZONE, CUTOFF),
        )
    assert result.stock.stock == 0
    assert result.quantity == -12


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ('tool = "record_stock_out"', "not a write tool"),
        ("args = { weight_kg = 88.0 }", "the runner chooses the idempotency key"),
        ('at = "08:12"', "earlier than the turn before it"),
        ('reads = ["get_day"]', "are not read tools"),
    ],
)
def test_a_malformed_label_is_refused(tmp_path: Path, change: str, message: str) -> None:
    broken = {
        'tool = "record_stock_out"': 'tool = "delete_everything"',
        "args = { weight_kg = 88.0 }": 'args = { weight_kg = 88.0, key = "abcdefgh" }',
        'at = "08:12"': 'at = "08:00"',
        'reads = ["get_day"]': 'reads = ["log_intake"]',
    }[change]
    path = tmp_path / "day.toml"
    path.write_text(LABEL.read_text(encoding="utf-8").replace(change, broken), encoding="utf-8")
    with pytest.raises(LabelError, match=message):
        load(path, TIME_ZONE, CUTOFF)


def test_the_check_reports_a_write_the_server_refuses(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    despensa, registro = write(tmp_path / "wb")
    good = [str(despensa), str(registro), str(OVERRIDES), str(LABEL)]
    assert main(good) == 0
    bad = tmp_path / "day.toml"
    bad.write_text(  # the setup's plan names a product the seed leaves out
        LABEL.read_text(encoding="utf-8").replace('product_id = "Leche prueba"',
                                                  'product_id = "Pastel prueba"'),
        encoding="utf-8",
    )  # fmt: skip
    assert main([*good[:3], str(bad)]) == 1
    assert "no product named 'Pastel prueba'" in capsys.readouterr().out
