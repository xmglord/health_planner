"""Strength sessions through an MCP client: proposed, saved, logged (requirements §8)."""

import copy
import json
from collections.abc import AsyncIterator
from datetime import date, timedelta
from itertools import count
from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa
from mcp import Client
from pydantic import ValidationError

from health_planner.__main__ import program_command
from health_planner.config import Settings
from health_planner.db import schema as t
from health_planner.domain import loads
from health_planner.domain.errors import DomainError
from health_planner.server import build_server
from health_planner.service.program import ProgramIn, load_program
from tests import training_world as w
from tests.test_get_day import SETTINGS

pytestmark = pytest.mark.anyio

KEYS = (f"training-{n:04}" for n in count())
SHELL = {"Vest": ["shell"]}


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def client(engine: sa.Engine) -> AsyncIterator[Client]:
    w.seed(engine)
    settings = Settings(SETTINGS.database_url, SETTINGS.time_zone, SETTINGS.day_cutoff,
                        training_tools=True)  # fmt: skip
    async with Client(build_server(settings, engine, now=lambda: w.NOW)) as c:
        yield c


async def call(c: Client, tool: str, /, **arguments: Any) -> Any:
    r = await c.call_tool(tool, arguments)
    assert not r.is_error, r.structured_content
    return r.structured_content


async def refused(c: Client, tool: str, /, **arguments: Any) -> str:
    r = await c.call_tool(tool, arguments)
    assert r.is_error
    assert r.structured_content is not None
    return str(r.structured_content["code"])


def by_name(lines: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {x["exercise"]: x for x in lines}


async def plan(c: Client, day: date = w.MONDAY, **asked: Any) -> dict[str, Any]:
    p = await call(c, "propose_session", day=day.isoformat(), session_type="Full body", **asked)
    saved = await call(c, "save_session", proposal_id=p["proposal_id"], day=day.isoformat(),
                       key=next(KEYS), send_to_watch=False)  # fmt: skip
    return dict(saved["training_day"]["planned"][-1])


async def log(c: Client, day: date, *exercises: dict[str, Any], **extra: Any) -> dict[str, Any]:
    done = await call(c, "log_session", day=day.isoformat(), exercises=list(exercises),
                      key=next(KEYS), **extra)  # fmt: skip
    return dict(done)


def sets(*values: float) -> list[dict[str, Any]]:
    return [{"value": v} for v in values]


# The first session ----------------------------------------------------------------------------


async def test_the_first_session_starts_at_the_bottom_of_each_range(client: Client) -> None:
    p = await call(client, "propose_session")  # Monday: the pattern suggests it
    assert (p["day"], p["session_type"]) == ("2027-03-01", "Full body")
    lines = by_name(p["exercises"])
    row, squat = lines["Ring row"], lines["Split squat"]
    assert (row["outcome"], row["targets"], row["load"]) == ("first_time", [8, 8, 8], SHELL)
    assert (row["track"], row["station"], row["note"]) == ("Row", "Rings", "palms facing")
    assert (squat["targets"], squat["load_kg"], squat["per_side"]) == ([10, 10], 12, True)
    assert lines["Plank"]["measure"] == "seconds"
    assert [lines[n]["segment"] for n in ("Diamond push-up", "Push-up")] == [1, 2]
    assert lines["Diamond push-up"]["position"] == lines["Push-up"]["position"]


async def test_proposing_plans_nothing_and_saving_does(client: Client) -> None:
    p = await call(client, "propose_session")
    assert (await call(client, "get_training_day"))["planned"] == []
    saved = await call(
        client, "save_session", proposal_id=p["proposal_id"], day="2027-03-01", key=next(KEYS)
    )
    assert not saved["on_watch"]  # no Garmin here: the plan is stored anyway
    saved = saved["training_day"]
    (session,) = saved["planned"]
    assert session["exercises"] == p["exercises"]  # exactly what the user read
    assert (session["status"], session["outdated"]) == ("saved", [])
    again = await call(client, "get_training_day")
    assert again["planned"] == saved["planned"]


async def test_saving_again_replaces_the_pending_session(client: Client) -> None:
    await plan(client)
    await plan(client, changes=[{"exercise": "Plank", "action": "drop", "reason": "no time"}])
    (session,) = (await call(client, "get_training_day"))["planned"]
    assert "Plank" not in by_name(session["exercises"])


# Logging and what comes next --------------------------------------------------------------------


async def test_done_as_planned_moves_every_exercise_up(client: Client) -> None:
    await plan(client)
    done = await log(client, w.MONDAY, {"exercise": "Ring row", "sets": sets(9, 9, 8)},
                     others_as_prescribed=True)  # fmt: skip
    got = by_name(done["exercises"])
    assert [s["value"] for s in got["Ring row"]["sets"]] == [9, 9, 8]
    assert [s["target"] for s in got["Ring row"]["sets"]] == [8, 8, 8]
    assert got["Ring row"]["next"]["targets"] == [10, 10, 9]
    assert [(s["number"], s["side"]) for s in got["Split squat"]["sets"]] == [
        (1, "left"), (1, "right"), (2, "left"), (2, "right"),
    ]  # fmt: skip
    assert got["Plank"]["next"]["targets"] == [35, 35]
    assert done["not_done"] == []
    assert (await call(client, "get_training_day"))["planned"][0]["status"] == "done"
    later = await call(client, "propose_session", day="2027-03-04")
    row = by_name(later["exercises"])["Ring row"]
    assert (row["outcome"], row["targets"]) == ("progress_reps", [10, 10, 9])
    assert row["last_time"] == {
        "day": "2027-03-01", "exercise": "Ring row", "values": [9, 9, 8], "load": SHELL,
        "load_kg": 1,
    }  # fmt: skip


async def test_what_is_left_out_was_not_done(client: Client) -> None:
    await plan(client)
    done = await log(client, w.MONDAY, {"exercise": "Row", "as_prescribed": True})
    assert [e["exercise"] for e in done["exercises"]] == ["Ring row"]
    assert done["not_done"] == ["Split squat", "Diamond push-up", "Push-up", "Plank"]
    later = await call(client, "propose_session", day="2027-03-04")
    assert by_name(later["exercises"])["Split squat"]["outcome"] == "first_time"


async def test_the_top_of_the_range_raises_the_load_then_the_variation(client: Client) -> None:
    """Ring rows at 10 twice over the jump margin take the next bag; the ladder follows."""
    day = w.MONDAY
    loads, exercises = [], []
    for _ in range(9):
        p = await plan(client, day)
        row = next(x for x in p["exercises"] if x["track"] == "Row")
        loads.append(row["load_kg"])
        exercises.append(row["exercise"])
        await log(client, day, {"exercise": "Row", "sets": sets(12, 12, 12)})
        day += timedelta(days=3)
    first = exercises.index("Feet-up row")
    assert loads[:first] == sorted(loads[:first])
    assert loads[0] == 1
    assert loads[first - 1] == 8  # shell and both bags, before the harder variation
    assert loads[first] == 3  # the heaviest at or under half of 8: shell and small pair


async def test_an_extra_set_counts_and_a_free_exercise_gets_its_history(client: Client) -> None:
    await plan(client)
    done = await log(
        client,
        w.MONDAY,
        {"exercise": "Ring row", "sets": sets(8, 8, 8, 6)},
        {"exercise": "Side bend", "sets": sets(10, 10), "load": {"Dumbbells": ["8 kg"]}},
    )
    got = by_name(done["exercises"])
    assert got["Ring row"]["sets"][3]["target"] is None
    assert got["Ring row"]["next"]["targets"] == [9, 9, 9]  # the weak extra set costs nothing
    bend = got["Side bend"]["next"]
    assert (bend["targets"], bend["load_kg"]) == ([11, 11, 11], 8)  # the set left out follows
    p = await call(
        client, "propose_session", day="2027-03-04",
        changes=[{"exercise": "side bend", "action": "add", "reason": "asked"}],
    )  # fmt: skip
    assert by_name(p["exercises"])["Side bend"]["load"] == {"Dumbbells": ["8 kg"]}


async def test_a_one_off_session_is_not_the_starting_point(client: Client) -> None:
    await plan(client)
    await log(client, w.MONDAY, {"exercise": "Ring row", "sets": sets(9, 9, 9)})
    day = w.MONDAY + timedelta(days=3)
    await log(client, day, {"exercise": "Ring row", "sets": sets(5, 5), "one_off": True})
    p = await call(client, "propose_session", day="2027-03-08")
    assert by_name(p["exercises"])["Ring row"]["targets"] == [10, 10, 10]


async def test_a_session_moved_to_the_next_day_keeps_its_day(client: Client) -> None:
    session = await plan(client)
    done = await log(client, date(2027, 3, 2), {"exercise": "Row", "as_prescribed": True},
                     planned_session_id=session["id"])  # fmt: skip
    assert done["day"] == "2027-03-01"


async def test_nothing_is_logged_twice(client: Client) -> None:
    await plan(client)
    row = {"exercise": "Ring row", "as_prescribed": True}
    first = await call(client, "log_session", exercises=[row], key="the-same-key")
    assert await call(client, "log_session", exercises=[row], key="the-same-key") == first
    again = {"exercise": "Ring row", "sets": sets(8)}
    assert await refused(client, "log_session", exercises=[again], key=next(KEYS)) == (
        "invalid_argument"
    )


@pytest.mark.parametrize(
    ("exercise", "code"),
    [
        ({"exercise": "Cartwheel", "sets": sets(8)}, "not_found"),
        ({"exercise": "Ring row"}, "invalid_argument"),
        ({"exercise": "Ring row", "sets": [{"value": 8, "side": "left"}]}, "invalid_argument"),
        ({"exercise": "Ring row", "sets": sets(8), "load": {"Vest": ["huge"]}}, "invalid_argument"),
        ({"exercise": "Side bend", "as_prescribed": True}, "invalid_argument"),
    ],
)
async def test_a_refused_log_writes_nothing(
    client: Client, engine: sa.Engine, exercise: dict[str, Any], code: str
) -> None:
    await plan(client)
    assert await refused(client, "log_session", exercises=[exercise], key=next(KEYS)) == code
    with engine.connect() as conn:
        assert conn.execute(sa.select(t.training_session)).all() == []


# RIR and corrections ----------------------------------------------------------------------------


async def test_a_hold_is_not_missing_its_rir(client: Client) -> None:
    done = await log(client, w.MONDAY, {"exercise": "Ring row", "sets": sets(8)},
                     {"exercise": "Plank", "sets": sets(30)})  # fmt: skip
    assert done["missing_rir"] == ["Ring row"]


async def test_rir_arrives_in_one_message(client: Client, engine: sa.Engine) -> None:
    await plan(client)
    done = await log(client, w.MONDAY, {"exercise": "Ring row", "as_prescribed": True},
                     {"exercise": "Split squat", "as_prescribed": True})  # fmt: skip
    assert done["missing_rir"] == ["Ring row", "Split squat"]
    r = await call(
        client,
        "annotate_sets",
        session_id=done["id"],
        key=next(KEYS),
        note="slept badly",
        sets=[
            {"exercise": "ring row", "number": 1, "rir": 3},
            {"exercise": "ring row", "number": 2, "rir": 2},
            {"exercise": "ring row", "number": 3, "rir": 1, "value": 10, "note": "strong"},
            {"exercise": "split squat", "number": 1, "rir": 2},
            {"exercise": "split squat", "number": 7, "rir": 2},
        ],
    )
    got = by_name(r["session"]["exercises"])
    assert [(s["value"], s["rir"]) for s in got["Ring row"]["sets"]] == [(8, 3), (8, 2), (10, 1)]
    assert [s["rir"] for s in got["Split squat"]["sets"]] == [2, 2, None, None]
    assert r["session"]["missing_rir"] == ["Split squat"]
    assert [n["number"] for n in r["not_placed"]] == [7]  # returned, not placed by guess
    assert r["session"]["note"] == "slept badly"
    assert got["Ring row"]["next"]["targets"] == [9, 9, 11]  # past the top: a big bag is next
    with engine.connect() as conn:  # the first version of each set is still there (I8)
        old = sa.select(sa.func.count()).where(t.logged_set.c.superseded_by.is_not(None))
        assert conn.execute(old).scalar_one() == 5


# What the user changes --------------------------------------------------------------------------


async def test_marks_say_what_is_missing_or_sore_and_remove_nothing(client: Client) -> None:
    p = await call(client, "propose_session", unavailable=["rings"], sore=["knee_left", "grip"])
    lines = by_name(p["exercises"])
    assert lines["Ring row"]["marks"] == ["needs:Rings", "loads:grip"]
    assert lines["Split squat"]["marks"] == ["loads:knee_left"]
    assert lines["Plank"]["marks"] == []
    assert await refused(client, "propose_session", unavailable=["trampoline"]) == "not_found"


async def test_a_replacement_keeps_its_reason_and_its_own_history(client: Client) -> None:
    change = {"exercise": "Ring row", "action": "replace", "replacement": "Side bend",
              "reason": "rain"}  # fmt: skip
    session = await plan(client, changes=[change])
    line = session["exercises"][0]
    assert (line["exercise"], line["override_reason"]) == ("Side bend", "rain")
    assert line["outcome"] == "first_time"


async def test_an_override_can_lower_but_not_jump(client: Client) -> None:
    await log(client, w.MONDAY, {"exercise": "Split squat", "sets": sets(10, 10),
                                 "load": {"Dumbbells": ["6 kg"]}})  # fmt: skip

    def override(part: str, targets: list[int]) -> list[dict[str, Any]]:
        return [{"exercise": "Split squat", "action": "override", "reason": "back from a trip",
                 "load": {"Dumbbells": [part]}, "targets": targets}]  # fmt: skip

    day = "2027-03-04"
    light = await call(client, "propose_session", day=day, changes=override("4 kg", [8]))
    line = by_name(light["exercises"])["Split squat"]
    assert (line["kind"], line["load_kg"], line["targets"]) == ("override", 8, [8])
    next_step = await call(client, "propose_session", day=day, changes=override("8 kg", [8]))
    assert by_name(next_step["exercises"])["Split squat"]["load_kg"] == 16
    assert (
        await refused(client, "propose_session", day=day, changes=override("10 kg", [8]))
        == "out_of_range"
    )


async def test_a_hold_repeats_until_it_is_released(client: Client) -> None:
    await plan(client)
    await log(client, w.MONDAY, {"exercise": "Ring row", "as_prescribed": True})
    hold = {"exercise": "Ring row", "action": "hold", "reason": "it was hard"}
    day = date(2027, 3, 4)
    session = await plan(client, day, changes=[hold])
    assert session["outdated"] == []
    line = session["exercises"][0]
    assert (line["outcome"], line["kind"], line["targets"]) == ("hold", "hold", [8, 8, 8])
    state = await call(client, "get_training_day")
    assert [h["exercise"] for h in state["holds"]] == ["Row"]
    await log(client, day, {"exercise": "Ring row", "as_prescribed": True})
    held = await call(client, "propose_session", day="2027-03-08")
    assert held["exercises"][0]["targets"] == [8, 8, 8]
    await plan(client, date(2027, 3, 8), changes=[hold | {"action": "release"}])
    state = await call(client, "get_training_day", day="2027-03-08")
    assert state["holds"] == []
    assert state["planned"][0]["exercises"][0]["targets"] == [9, 9, 9]


# A plan made ahead ------------------------------------------------------------------------------


async def test_a_plan_says_when_something_it_read_changed(client: Client) -> None:
    await plan(client, date(2027, 3, 4))
    await log(client, w.MONDAY, {"exercise": "Plank", "sets": sets(40, 40)})
    (session,) = (await call(client, "get_training_day", day="2027-03-04"))["planned"]
    (changed,) = session["outdated"]
    assert (changed["exercise"], changed["now"]["targets"]) == ("Plank", [45, 45])
    assert by_name(session["exercises"])["Plank"]["targets"] == [30, 30]  # until they accept


async def test_a_stale_proposal_is_not_saved(client: Client) -> None:
    p = await call(client, "propose_session", day="2027-03-04")
    await log(client, w.MONDAY, {"exercise": "Plank", "sets": sets(40, 40)})
    save = {"proposal_id": p["proposal_id"], "day": "2027-03-04", "key": next(KEYS)}
    assert await refused(client, "save_session", **save) == "plan_changed"
    assert await refused(client, "save_session", **save | {"day": "2027-03-05"}) == "not_found"


async def test_a_day_without_a_session_type_asks_which(client: Client) -> None:
    assert await refused(client, "propose_session", day="2027-03-02") == "not_found"


# The program ------------------------------------------------------------------------------------


async def test_the_tools_are_off_until_they_are_turned_on(engine: sa.Engine) -> None:
    async with Client(build_server(SETTINGS, engine)) as c:
        names = {x.name for x in (await c.list_tools()).tools}
    assert "get_day" in names
    assert "propose_session" not in names


def reload(engine: sa.Engine, program: dict[str, Any], day: date = w.MONDAY) -> list[str]:
    with engine.begin() as conn:
        return load_program(conn, ProgramIn.model_validate(program), day, w.NOW)


async def test_loading_the_same_program_changes_nothing(engine: sa.Engine) -> None:
    w.seed(engine)
    assert reload(engine, w.PROGRAM) == []


async def test_new_parameters_apply_from_their_day(client: Client, engine: sa.Engine) -> None:
    changed = copy.deepcopy(w.PROGRAM)
    changed["exercises"][0]["r_min"] = 5
    del changed["exercises"][6]  # the side bend
    changes = reload(engine, changed, date(2027, 3, 10))
    assert changes == ["Ring row: r_min from 2027-03-10", "retired exercise Side bend"]
    before = await call(client, "propose_session", day="2027-03-04")
    after = await call(client, "propose_session", day="2027-03-11")
    assert before["exercises"][0]["targets"] == [8, 8, 8]
    assert after["exercises"][0]["targets"] == [5, 5, 5]


async def test_a_part_already_used_cannot_go(client: Client, engine: sa.Engine) -> None:
    await log(client, w.MONDAY, {"exercise": "Ring row", "sets": sets(8), "load": SHELL | {
        "Vest": ["shell", "small pair"]}})  # fmt: skip
    changed = copy.deepcopy(w.PROGRAM)
    del changed["implements"][0]["loads"][1]
    with pytest.raises(DomainError):
        reload(engine, changed)


async def test_parts_that_weigh_the_same_are_all_accepted() -> None:
    parts = (loads.Part("shell", 1.0, True), loads.Part("one", 3.0), loads.Part("other", 3.0))
    vest = loads.Slot("Vest", loads.Implement("configurable", "kg", parts))
    for used in (["shell", "one"], ["shell", "other"], ["other", "shell"]):
        assert loads.total_kg([vest], {"Vest": used}) == 4
    with pytest.raises(DomainError):
        loads.total_kg([vest], {"Vest": ["one"]})  # never without its shell


async def test_a_program_that_does_not_hold_together_is_refused() -> None:
    broken = copy.deepcopy(w.PROGRAM)
    broken["tracks"][0]["exercise"] = "Cartwheel"
    broken["session_types"][0]["items"][2]["segment"] = None
    with pytest.raises(ValidationError, match=r"Cartwheel.*segment"):
        ProgramIn.model_validate(broken)


async def test_the_command_writes_only_with_apply(
    engine: sa.Engine, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    file = tmp_path / "program.json"
    file.write_text(json.dumps(w.PROGRAM))

    def stored() -> int:
        with engine.connect() as conn:
            return len(conn.execute(sa.select(t.exercise)).all())

    assert program_command([str(file)], w.NOW) == 0
    assert "not written" in capsys.readouterr().out
    assert stored() == 0
    assert program_command([str(file), "--apply"], w.NOW) == 0
    assert stored() == len(w.PROGRAM["exercises"])
    file.write_text(json.dumps(w.PROGRAM | {"tracks": []}))
    assert program_command([str(file), "--apply"], w.NOW) == 1
