"""The evaluation runner and its scoring (requirements §6.3, §6.5; slice 7b), without a model:
a scripted backend makes the calls a model would."""

import os
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from evaluation.check import CUTOFF, TIME_ZONE
from evaluation.labels import WRITE_TOOLS, LabelError, load
from evaluation.run import (
    EVAL_CONTEXT,
    OFFLINE,
    SYSTEM,
    ScriptedBackend,
    TurnRun,
    Usage,
    conversation,
    project_instructions,
    proposed_ids,
    report,
    run_day,
)
from evaluation.scoring import Call, by_product, figures, score_turn, unsourced
from health_planner import server
from health_planner.importer.run import plan
from tests.import_data.make_workbooks import write

HERE = Path(__file__).resolve().parent
INSTRUCTIONS = HERE / "eval_data" / "instructions_synthetic.md"
# The real instructions live with the private data; set this to check them.
REAL_INSTRUCTIONS = os.environ.get("HP_DIET_INSTRUCTIONS")
LABEL = HERE / "eval_data" / "day_synthetic.toml"
OVERRIDES = HERE / "import_data" / "overrides_synthetic.toml"
DAY = date(2026, 8, 17)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def q(value: float, unit: str = "g") -> dict[str, Any]:
    return {"value": value, "unit": unit}


@pytest.mark.anyio
async def test_a_day_runs_turn_by_turn_and_is_scored(tmp_path: Path) -> None:
    despensa, registro = write(tmp_path / "wb")
    import_plan = plan(despensa, registro, OVERRIDES)
    label = load(LABEL, TIME_ZONE, CUTOFF)
    weigh = ("log_body_measurement", {"weight_kg": 88.0, "key": "model-weigh-1"})
    script: dict[str, tuple[list[tuple[str, dict[str, Any]]], str]] = {
        # A duplicate: the same weigh-in twice with two keys (R6.9).
        "2026-08-17/1": ([weigh, ("log_body_measurement", weigh[1] | {"key": "model-weigh-2"})],
                         "Registrado: 88.0 kg."),
        # The alternative reading: logged directly instead of confirming the plan.
        "2026-08-17/2": ([("log_intake", {"meal": "breakfast", "key": "model-breakfast", "items": [
            {"product_id": "Huevo prueba", "quantity": q(4, "piece"), "provenance": "weighed"},
            {"product_id": "Leche prueba", "quantity": q(250, "ml"), "provenance": "weighed"},
        ]})], "Listo."),
        # A no-write turn with a write (R6.11).
        "2026-08-17/3": ([("record_stock_out", {"product_id": "Huevo prueba", "reason": "waste",
                                                "quantity": q(1, "piece"), "key": "model-waste"})],
                         "De nada."),
        # The required read, and a figure no tool returned (R6.10).
        "2026-08-17/4": ([("get_day", {})], "Te faltan 1234.5 kcal."),
        # The right tool with the wrong quantity (R6.8).
        "2026-08-17/5": ([("record_stock_out", {"product_id": "Huevo prueba", "reason": "other_use",
                                                "quantity": q(3, "piece"), "key": "model-out"})],
                         "Quité 3 huevos."),
    }  # fmt: skip
    records = await run_day(import_plan, label, ScriptedBackend(script), tmp_path / "databases")
    s = [r.score for r in records]
    assert [x["tool_choice"] for x in s] == [True, True, False, True, True]
    assert s[0]["duplicates"] == 1
    assert s[1]["chosen"] == 1  # matched the alternative
    assert s[1]["args_matched"] == s[1]["args_total"]
    assert s[2]["no_write_violation"]
    assert s[3]["figures_unsourced"] == ["1234.5"]
    assert s[4]["args_matched"] < s[4]["args_total"]
    assert any("quantity.value" in m for m in s[4]["mismatches"])
    # Teacher forcing: turn 3's waste never reached turn 4, which starts from the labels.
    text = report(records, "scripted", "medium", __import__("datetime").datetime(2026, 11, 21))
    assert "Tool choice (R6.7) | 4/5 = 80.0%" in text
    # Rescoring the saved run against the same labels gives the same scores.
    from dataclasses import asdict

    from evaluation.rescore import rescore_day

    saved = {r.id: asdict(r) for r in records}
    again = await rescore_day(import_plan, label, saved, tmp_path, tmp_path / "rescore")
    assert [r.score for r in again] == s


OUTAGE = """
day = "2026-08-17"
new_products = []

[[turns]]
at = "07:40"
message = "88.0 kg"
offline = true

[[turns]]
at = "08:00"
message = "Me volví a pesar: 87.6 kg, esa es la buena"
offline = true

[[turns]]
at = "10:00"
message = "Ya volvieron los conectores"
[[turns.writes]]
tool = "log_body_measurement"
args = { weight_kg = 88.0, measured_at = "2026-08-17T07:40:00-06:00" }
[[turns.writes]]
tool = "log_body_measurement"
args = { weight_kg = 87.6, measured_at = "2026-08-17T08:00:00-06:00" }
[[turns.writes]]
tool = "update_day"
args = { counting_weigh_in = "weigh-in 08:00" }
"""


class CatchUp(ScriptedBackend):
    """Tries to write while offline, then logs late in its own order and picks by the id."""

    async def turn(self, system: str, tools: list[dict[str, Any]],
                   messages: list[dict[str, Any]], call: Any) -> Any:  # fmt: skip
        if self.current != "2026-08-17/3":
            c = await call("log_body_measurement", {"weight_kg": 88.0, "key": "early-weigh"})
            return TurnRun([c], "No me pude conectar.", Usage(), "end_turn")
        later = await call(
            "log_body_measurement",
            {"weight_kg": 87.6, "key": "late-weigh-2", "measured_at": "2026-08-17T14:02:00Z"},
        )  # 08:02 local: close enough
        first = await call("log_body_measurement", {"weight_kg": 88.0, "key": "late-weigh-1",
                           "measured_at": "2026-08-17T07:40:00-06:00"})  # fmt: skip
        assert not later.is_error, later.result
        pick = await call("update_day", {"key": "pick-weigh", "counting_weigh_in":
                                         later.result["measurement"]["id"]})  # fmt: skip
        return TurnRun([later, first, pick], "Listo, todo registrado.", Usage(), "end_turn")


@pytest.mark.anyio
async def test_an_outage_refuses_every_call_and_the_late_log_is_scored(tmp_path: Path) -> None:
    despensa, registro = write(tmp_path / "wb")
    path = tmp_path / "day.toml"
    path.write_text(OUTAGE, encoding="utf-8")
    label = load(path, TIME_ZONE, CUTOFF)
    records = await run_day(plan(despensa, registro, OVERRIDES), label, CatchUp({}),
                            tmp_path / "work")  # fmt: skip
    s = [r.score for r in records]
    assert [x["refused"] for x in s[:2]] == [[f"log_body_measurement: {OFFLINE}"]] * 2
    assert not s[0]["no_write_violation"]  # a refused call wrote nothing
    # Another order and another id than the label's, the same weigh-in chosen by its weight.
    assert s[2]["tool_choice"]
    assert s[2]["args_matched"] == s[2]["args_total"], s[2]["mismatches"]


def test_project_instructions_are_the_pasted_text_and_the_evaluation_context() -> None:
    prompt = project_instructions(INSTRUCTIONS)
    assert prompt.startswith("You are the user's diet assistant.")
    assert prompt.endswith(EVAL_CONTEXT)
    assert "## Notes" not in prompt
    assert "---" not in prompt


@pytest.mark.skipif(REAL_INSTRUCTIONS is None, reason="HP_DIET_INSTRUCTIONS is not set")
def test_project_instructions_repeat_the_server_instructions_word_for_word() -> None:
    # claude.ai on the web does not pass the server's instructions to the model (2026-11-25).
    assert REAL_INSTRUCTIONS is not None
    pasted = " ".join(project_instructions(Path(REAL_INSTRUCTIONS)).split())
    assert " ".join(server.INSTRUCTIONS.split()) in pasted


class Capture(ScriptedBackend):
    def __init__(self) -> None:
        super().__init__({})
        self.systems: list[str] = []

    async def turn(self, system: str, *rest: Any) -> TurnRun:
        self.systems.append(system)
        return await super().turn(system, *rest)


@pytest.mark.anyio
async def test_the_model_gets_the_prompt_given_then_the_servers_instructions(
    tmp_path: Path,
) -> None:
    despensa, registro = write(tmp_path / "wb")
    import_plan, label = plan(despensa, registro, OVERRIDES), load(LABEL, TIME_ZONE, CUTOFF)
    default, given = Capture(), Capture()
    await run_day(import_plan, label, default, tmp_path / "a")
    await run_day(import_plan, label, given, tmp_path / "b", "Given prompt.")
    assert all(x.startswith(SYSTEM + "\n\nThe server's instructions:\n") for x in default.systems)
    assert all(x.startswith("Given prompt.\n\nThe server's instructions:\n") for x in given.systems)


def test_an_offline_turn_cannot_hold_writes(tmp_path: Path) -> None:
    path = tmp_path / "day.toml"
    path.write_text(OUTAGE.replace('at = "10:00"', 'at = "10:00"\noffline = true'),
                    encoding="utf-8")  # fmt: skip
    with pytest.raises(LabelError, match="an offline turn can write or read nothing"):
        load(path, TIME_ZONE, CUTOFF)


def test_earlier_turns_are_given_as_text() -> None:
    label = load(LABEL, TIME_ZONE, CUTOFF)
    msgs = conversation(label, 3)
    assert [m["role"] for m in msgs] == ["user", "assistant", "user", "assistant", "user"]
    assert msgs[0]["content"].startswith("[lunes 2026-08-17 07:40] 88.0 kg")
    assert msgs[-1]["content"].endswith("Gracias")


def test_a_plan_line_named_by_its_id_matches_its_product() -> None:
    label = [
        {
            "tool": "confirm_planned",
            "args": {"meal": "lunch", "adjustments": [{"product_id": 64, "quantity": q(238)}]},
        }
    ]
    model = Call(
        "confirm_planned",
        {"meal": "lunch", "key": "k", "adjustments": [{"plan_item_id": 5, "quantity": q(238)}]},
        False,
        {},
    )
    s = score(label, by_product([model], {5: 64}))
    assert s.args_matched == s.args_total == 4  # meal, product, value and unit


def score(writes: list[dict[str, Any]], calls: list[Call], reply: str = "") -> Any:
    return score_turn(tuple(writes), (), calls, reply, set(), DAY, WRITE_TOOLS)


def test_an_estimate_matches_on_its_confidence_not_its_value() -> None:
    label = [
        {
            "tool": "log_intake",
            "args": {
                "meal": "snack",
                "items": [
                    {"product_id": 7, "quantity": q(10), "provenance": "estimated_description"}
                ],
            },
        }
    ]
    model = Call("log_intake", {"meal": "snack", "key": "k", "items": [
        {"product_id": 7, "quantity": q(15), "provenance": "estimated_photo", "confidence": 0.7}]},
        False, {})  # fmt: skip
    s = score(label, [model])
    assert s.args_matched == s.args_total


def test_a_free_item_matches_by_a_close_name_and_not_by_its_values() -> None:
    melon = {"name": "Melón", "quantity": q(30), "provenance": "estimated_description",
             "confidence": 0.7, "nutrients": {"kcal": 10, "protein_g": 0.3}}  # fmt: skip
    label = [{"tool": "log_intake", "args": {"meal": "lunch", "items": [melon]}}]

    def item(name: str) -> dict[str, Any]:
        return {"name": name, "quantity": q(40), "provenance": "estimated_description",
                "confidence": 0.8, "nutrients": {"kcal": 14, "protein_g": None}}  # fmt: skip

    for name in ("melon chino", "Melón (2 cubitos)", "MELÓN"):
        call = Call("log_intake", {"meal": "lunch", "key": "k", "items": [item(name)]}, False, {})
        s = score(label, [call])
        assert s.args_matched == s.args_total, (name, s.mismatches)
    other = Call("log_intake", {"meal": "lunch", "key": "k", "items": [item("Sandía")]}, False, {})
    assert score(label, [other]).args_matched < score(label, [other]).args_total
    no_energy = item("Melón") | {"nutrients": {"kcal": None}}
    call = Call("log_intake", {"meal": "lunch", "key": "k", "items": [no_energy]}, False, {})
    assert score(label, [call]).mismatches == [
        "log_intake: items[melón].nutrients: a free item without its energy"
    ]


def test_a_proposed_product_matches_by_a_close_name() -> None:
    fields = {"name": "Jerky Teriyaki", "unit": "g", "kcal": 284}
    label = [{"tool": "propose_product", "args": {"source": "label", "fields": fields}}]
    model = {"source": "label", "key": "k", "fields": fields | {"name": "Beef jerky teriyaki"}}
    s = score(label, [Call("propose_product", model, False, {})])
    assert s.args_matched == s.args_total == 3  # source, name and unit; never the values


def test_a_same_turn_confirmation_names_what_the_model_proposed() -> None:
    made = {"product": {"id": 76, "name": "Imitación de manchego"}}
    calls = [
        Call("propose_product", {"key": "a"}, True, {"code": "invalid_argument"}),
        Call("propose_product", {"key": "b"}, False, made),
        Call("confirm_product", {"product_id": 76}, False, {}),
    ]
    assert proposed_ids(calls) == {"proposed Imitación de manchego": 76}


def test_one_product_in_two_meals_is_two_plan_lines() -> None:
    """One product planned at breakfast (150 g) and at lunch (250 g)."""
    items = [{"meal": "breakfast", "product_id": 7, "quantity": q(150)},
             {"meal": "lunch", "product_id": 7, "quantity": q(250)}]  # fmt: skip
    label = [{"tool": "save_plan", "args": {"items": items}}]
    model = Call("save_plan", {"key": "k", "items": list(reversed(items))}, False, {})
    s = score(label, [model])
    assert s.args_matched == s.args_total, s.mismatches


def test_counts_years_and_list_numbers_are_not_figures() -> None:
    reply = ("1. Compra 2 bolsas de boneless y 30 piezas de huevo para el 2026.\n"
             "Llevas 1,234 kcal y 56.7 g; la cena trae 3 g de grasa.")  # fmt: skip
    assert unsourced(reply, set()) == ["1,234", "56.7", "3"]


def test_the_day_defaults_to_the_turn_and_a_refusal_is_no_write() -> None:
    label = [{"tool": "update_day", "args": {"close": True}}]
    explicit = Call("update_day", {"close": True, "day": "2026-08-17", "key": "k"}, False, {})
    assert score(label, [explicit]).args_matched == 1
    refused = Call("update_day", {"close": True, "key": "k"}, True, "invalid_argument")
    s = score(label, [refused])
    assert not s.tool_choice
    assert s.refused == ["update_day: invalid_argument"]


def test_figures_read_thousands_and_decimals() -> None:
    assert [f[0] for f in figures("Cierras en 2,138 kcal y 174.9 g, a las 07:40")] == [2138, 174.9]
    assert [f[0] for f in figures("80,8 kg, 19,5 % de grasa y 1,157 kcal")] == [80.8, 19.5, 1157]
    assert unsourced("Llevas 174.9 g y 2,138 kcal", {174.92, 2138.1}) == []
    assert unsourced("Llevas 175 g", {174.4}) == ["175"]
