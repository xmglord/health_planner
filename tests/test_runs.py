"""Runs to the watch and back, and the training week (requirements R8.26-R8.35)."""

import json
import os
from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import httpx2
import pytest
import sqlalchemy as sa
from starlette.testclient import TestClient

from health_planner.db import schema as t
from health_planner.domain.errors import DomainError
from health_planner.domain.run_steps import (
    Beat,
    Lap,
    RunRepeat,
    RunStep,
    build,
    in_order,
    judge,
    seconds,
)
from health_planner.domain.runs import Limits, Next, Rules
from health_planner.importer import runs as history
from health_planner.service.garmin import beats_of, run_payload
from tests import phone_world as w
from tests.fake_watch import DoneWatch, ran, recorded
from tests.test_auth import FakeWorld
from tests.test_phone_api import AUTH, PHONE, REDIRECT, SNAPSHOT, serve, token, write

LIMITS = Limits(133, 125, 167, 177, 133)
RULES = Rules()


@pytest.fixture
def watch() -> DoneWatch:
    return DoneWatch()


@pytest.fixture
def phone(engine: sa.Engine, watch: DoneWatch) -> Iterator[TestClient]:
    w.seed(engine)
    world = FakeWorld()
    with serve(engine, world, AUTH, watch=watch) as c:
        c.headers["authorization"] = f"Bearer {token(c, world, PHONE, REDIRECT)}"
        yield c


def ask(c: TestClient, call: str, /, **body: Any) -> httpx2.Response:
    return c.post(f"/api/v1/training/{call}", json={"day": w.TODAY.isoformat()} | body)


def training(c: TestClient) -> dict[str, Any]:
    return dict(c.get(SNAPSHOT).json()["training"])


# The steps ----------------------------------------------------------------------------------------


def test_each_kind_as_steps() -> None:
    easy = build(Next("easy", "progress", main_s=2100), LIMITS, RULES)
    assert [(s.role, s.seconds, s.high) for s in in_order(easy)] == [
        ("warmup", 300, None), ("main", 2100, 133), ("cooldown", 180, None),
    ]  # fmt: skip
    long = in_order(build(Next("long", "progress", distance_m=6600.0), LIMITS, RULES))
    assert [(s.metres, s.high) for s in long] == [(6600, 133)]
    hard = build(Next("intervals", "progress", repeats=5), LIMITS, RULES)
    repeat = hard[1]
    assert isinstance(repeat, RunRepeat)
    assert (repeat.times, [s.role for s in repeat.steps]) == (5, ["work", "recovery"])
    assert (repeat.steps[0].low, repeat.steps[0].high) == (167, 177)
    assert seconds(hard, None) == 600 + 5 * 420 + 300
    assert seconds(build(Next("long", "hold", distance_m=5000.0), LIMITS, RULES), None) is None


def test_the_payload_is_what_the_watch_takes() -> None:
    steps = build(Next("intervals", "start", repeats=4), LIMITS, RULES)
    payload = run_payload("Intervals", steps).to_dict()
    warm, repeat, cool = payload["workoutSegments"][0]["workoutSteps"]
    assert (warm["endConditionValue"], repeat["numberOfIterations"]) == (600, 4)
    work = repeat["workoutSteps"][0]
    assert (work["targetValueOne"], work["targetValueTwo"]) == (167, 177)
    assert work["targetType"]["workoutTargetTypeKey"] == "heart.rate.zone"
    assert cool["stepOrder"] == 5
    long = run_payload("Long", (RunStep("main", None, 6600.0, 93, 133),), 2999.6).to_dict()
    assert long["estimatedDurationInSecs"] == 3000
    step = long["workoutSegments"][0]["workoutSteps"][0]
    assert step["endCondition"]["conditionTypeKey"] == "distance"


def test_a_step_is_read_by_adding_its_laps() -> None:
    """The watch also cuts by kilometre, and keeps recording after the last step."""
    steps = build(Next("easy", "progress", main_s=600), LIMITS, RULES)
    laps = [Lap(0, 300, 500), Lap(1, 400, 1000), Lap(1, 200, 480), Lap(2, 180, 300),
            Lap(None, 60, 50)]  # fmt: skip
    beats = [Beat(s, 150 if 300 <= s < 360 or s >= 900 else 120) for s in range(1140)]
    judged = judge(steps, laps, beats, LIMITS)
    assert judged.main_s == 600
    assert judged.under_share == pytest.approx(0.9)
    assert len(judged.chart) == 48


@pytest.mark.parametrize(
    ("work", "rest", "cut", "well"),
    [(170, 120, 0, True), (160, 120, 0, False), (170, 140, 0, False), (170, 120, 3, False)],
)
def test_intervals_went_well_only_whole(work: int, rest: int, cut: int, well: bool) -> None:
    steps = build(Next("intervals", "start", repeats=4), LIMITS, RULES)
    laps, beats, at = [], [], 0.0
    for n, s in enumerate(in_order(steps)[: len(in_order(steps)) - cut]):
        length = float(s.seconds or 0)
        laps.append(Lap(n, length, 0))
        rate = {"work": work, "recovery": rest}.get(s.role, 110)
        beats += [Beat(at + x, rate) for x in range(int(length))]
        at += length
    judged = judge(steps, laps, beats, LIMITS)
    assert (judged.as_planned, judged.repeats) == (well, 3 if cut else 4)


def test_the_heart_rate_is_found_by_the_name_of_its_column() -> None:
    details = {
        "metricDescriptors": [
            {"key": "directSpeed", "metricsIndex": 0},
            {"key": "directHeartRate", "metricsIndex": 2},
            {"key": "sumElapsedDuration", "metricsIndex": 1},
        ],
        "activityDetailMetrics": [{"metrics": [2.5, 0.0, 101.0]}, {"metrics": [2.5, 1.0, None]}],
    }
    assert beats_of(details) == (Beat(0.0, 101),)
    assert beats_of({}) == ()


# On the phone -------------------------------------------------------------------------------------


def test_the_snapshot_says_the_week_and_the_next_runs(phone: TestClient) -> None:
    home = training(phone)
    monday = w.TODAY - timedelta(w.TODAY.weekday())
    assert [d["day"] for d in home["week"]][:1] == [monday.isoformat()]
    assert len(home["week"]) == 14
    by_day = {d["day"]: [s["code"] for s in d["sessions"]] for d in home["week"]}
    assert by_day[w.TODAY.isoformat()] == ["strength:Full body", "easy"]
    nexts = {n["kind"]: n for n in home["runs"]["next"]}
    assert (nexts["easy"]["outcome"], nexts["easy"]["main_s"]) == ("progress", 35 * 60)
    assert (nexts["long"]["outcome"], nexts["long"]["distance_m"]) == ("progress", 7100)
    assert nexts["intervals"]["repeats"] == 5
    assert home["runs"]["distance"]["limit_m"] > home["runs"]["distance"]["done_m"] > 0
    row = next(e for o in home["outlines"] for e in o["exercises"] if e["name"] == "Ring row")
    assert "Rings" in row["equipment"]


def test_a_run_goes_out_comes_back_and_moves_the_next(phone: TestClient, watch: DoneWatch) -> None:
    sent = ask(phone, "save_run", kind="easy", name="Easy run").json()
    assert (sent["on_watch"], sent["watch_problem"]) == (True, None)
    assert ask(phone, "save_run", kind="easy", name="Easy run").json()["on_watch"]
    assert len(watch.sent_runs) == 1  # the same run is not sent twice
    changed = ask(phone, "save_run", kind="intervals", name="Intervals").json()
    assert changed["day"]["planned"]["plan"]["kind"] == "intervals"
    assert len(watch.sent_runs) == 1  # the one it replaced is gone from the watch

    read = ask(phone, "read_run").json()
    assert read["asks"] == []
    (done,) = read["day"]["done"]
    assert (done["kind"], done["repeats"], done["as_planned"]) == ("intervals", 5, True)
    assert read["day"]["planned"] is None
    assert len(ask(phone, "read_run").json()["day"]["done"]) == 1  # stored once
    nexts = {n["kind"]: n for n in training(phone)["runs"]["next"]}
    assert (nexts["intervals"]["last"]["repeats"], nexts["intervals"]["repeats"]) == (5, 6)


def test_a_run_without_its_workout_is_asked_about(phone: TestClient, watch: DoneWatch) -> None:
    steps = build(Next("easy", "start", main_s=1800), LIMITS, RULES)
    watch.free_runs.append(ran(77, w.TODAY, steps))
    (asked,) = ask(phone, "read_run").json()["asks"]
    assert asked["activity_id"] == 77
    assert ask(phone, "confirm_run", activity_id=78, kind="easy").status_code == 404
    done = ask(phone, "confirm_run", activity_id=77, kind=None).json()["day"]["done"]
    assert [(d["kind"], d["repeats"]) for d in done] == [(None, 0)]
    assert ask(phone, "read_run").json()["asks"] == []


@pytest.mark.parametrize(("kind", "left"), [("easy", 0), ("long", 1), (None, 1)])
def test_the_planned_run_made_without_its_workout_is_done(
    phone: TestClient, watch: DoneWatch, kind: str | None, left: int
) -> None:
    """Started on the watch as any other run: it is the planned one when the user says so."""
    ask(phone, "save_run", kind="easy", name="Easy run")
    steps = build(Next("easy", "start", main_s=1800), LIMITS, RULES)
    watch.free_runs.append(ran(77, w.TODAY, steps))
    day = ask(phone, "confirm_run", activity_id=77, kind=kind).json()["day"]
    assert (day["planned"] is not None, len(day["done"])) == (bool(left), 1)
    training(phone)
    assert len(watch.sent_runs) == left


def test_a_run_waits_when_garmin_is_down(phone: TestClient, watch: DoneWatch) -> None:
    watch.down = True
    first = ask(phone, "save_run", kind="long", name="Long run").json()
    assert (first["on_watch"], bool(first["watch_problem"])) == (False, True)
    assert first["day"]["planned"]["on_watch"] is False
    watch.down = False
    assert ask(phone, "save_run", kind="long", name="Long run").json()["on_watch"]


def test_a_saved_week_changes_the_days_and_their_targets(phone: TestClient) -> None:
    tomorrow, after = w.TODAY + timedelta(1), w.TODAY + timedelta(2)
    plan = [
        {"day": tomorrow.isoformat(), "sessions": []},
        {"day": after.isoformat(), "sessions": ["long", "light:Core"]},
    ]
    r = write(phone, "save_training_week", days=plan)
    assert r.status_code == 200, r.text
    snapshot = phone.get(SNAPSHOT).json()
    types = {d["day"]: d["day_type"]["planned"] for d in snapshot["days"]}
    assert types[tomorrow.isoformat()] == "rest"
    assert types[after.isoformat()] == "strength_cardio"
    week = {d["day"]: d for d in snapshot["training"]["week"]}
    assert (week[tomorrow.isoformat()]["sessions"], week[tomorrow.isoformat()]["saved"]) == (
        [],
        True,
    )

    for wrong in (["strength:Swimming"], ["easy", "easy"], ["sprint"]):
        r = write(phone, "save_training_week", "key-wrong-1",
                  days=[{"day": after.isoformat(), "sessions": wrong}])  # fmt: skip
        assert r.json()["code"] == "invalid_argument", wrong
    past = [{"day": (w.TODAY - timedelta(2)).isoformat(), "sessions": []}]
    r = write(phone, "save_training_week", "key-wrong-2", days=past)
    assert r.json()["code"] == "invalid_argument"


def test_a_day_turned_to_rest_leaves_nothing_on_the_watch(
    phone: TestClient, watch: DoneWatch
) -> None:
    proposal = ask(phone, "propose", session_type="Full body").json()["proposal_id"]
    assert ask(phone, "save", key="key-save-1", proposal_id=proposal).json()["on_watch"]
    assert ask(phone, "save_run", kind="easy", name="Easy run").json()["on_watch"]
    assert (len(watch.sent), len(watch.sent_runs)) == (1, 1)
    today = w.TODAY.isoformat()

    # Without the run, the session stays.
    days = [{"day": today, "sessions": ["strength:Full body"]}]
    assert write(phone, "save_training_week", "key-week-1", days=days).status_code == 200
    assert (len(watch.sent), len(watch.sent_runs)) == (1, 0)

    # Garmin does not answer: the day is rest anyway, and the workout goes with the next snapshot.
    watch.down = True
    days = [{"day": today, "sessions": []}]
    assert write(phone, "save_training_week", "key-week-2", days=days).status_code == 200
    assert len(watch.sent) == 1
    watch.down = False
    home = training(phone)
    assert watch.sent == {}
    assert next(d for d in home["days"] if d["day"] == today)["planned"] == []
    assert next(d for d in home["runs"]["days"] if d["day"] == today)["planned"] is None


def _types(c: TestClient) -> dict[str, tuple[str | None, str | None]]:
    days = c.get(SNAPSHOT).json()["days"]
    return {d["day"]: (d["day_type"]["actual"], d["day_type"]["effective"]) for d in days}


def _nothing_run_yesterday(engine: sa.Engine) -> None:
    """The synthetic world has a run then: it goes one day earlier, still there to build on."""
    yesterday, r = w.TODAY - timedelta(1), t.run_log
    with engine.begin() as conn:
        conn.execute(sa.update(r).where(r.c.day == yesterday).values(day=yesterday - timedelta(1)))


def test_what_was_not_done_yesterday_goes_to_today(
    phone: TestClient, watch: DoneWatch, engine: sa.Engine
) -> None:
    _nothing_run_yesterday(engine)
    yesterday, today = (w.TODAY - timedelta(1)).isoformat(), w.TODAY.isoformat()
    sent = ask(phone, "save_run", day=yesterday, kind="long", name="Long run").json()
    assert sent["on_watch"]
    proposal = ask(phone, "propose", day=yesterday, session_type="Core").json()["proposal_id"]
    assert ask(phone, "save", day=yesterday, key="key-save-1", proposal_id=proposal).is_success

    # Only the run did not happen: the session still waits, though the week never had it.
    days = [
        {"day": yesterday, "sessions": ["strength:Core"]},
        {"day": today, "sessions": ["strength:Full body", "easy", "long"]},
    ]
    r = write(phone, "save_training_week", "key-week-1", days=days)
    assert r.status_code == 200, r.text
    home = training(phone)
    assert (len(watch.sent), len(watch.sent_runs)) == (1, 0)
    assert next(d for d in home["runs"]["days"] if d["day"] == yesterday)["planned"] is None
    assert _types(phone)[yesterday] == ("strength", "strength")
    there = next(d for d in home["week"] if d["day"] == today)["sessions"]
    assert [s["code"] for s in there] == ["strength:Full body", "easy", "long"]

    days = [{"day": yesterday, "sessions": []}]
    assert write(phone, "save_training_week", "key-week-2", days=days).status_code == 200
    training(phone)
    assert watch.sent == {}
    assert _types(phone)[yesterday] == ("rest", "rest")


def test_yesterday_keeps_what_was_done(phone: TestClient, engine: sa.Engine) -> None:
    _nothing_run_yesterday(engine)
    yesterday = (w.TODAY - timedelta(1)).isoformat()
    ask(phone, "save_run", day=yesterday, kind="easy", name="Easy run")
    assert len(ask(phone, "read_run", day=yesterday).json()["day"]["done"]) == 1
    days = [{"day": yesterday, "sessions": []}]
    assert write(phone, "save_training_week", days=days).status_code == 200
    ran_on = next(d for d in training(phone)["runs"]["days"] if d["day"] == yesterday)
    assert len(ran_on["done"]) == 1
    assert _types(phone)[yesterday] == ("cardio", "cardio")


def test_a_type_said_by_hand_follows_the_sessions_again(phone: TestClient) -> None:
    today = w.TODAY.isoformat()
    assert write(phone, "update_day", "key-type-1", day=today, actual_type="rest").is_success
    days = [{"day": today, "sessions": ["easy"]}]
    assert write(phone, "save_training_week", "key-week-1", days=days).status_code == 200
    assert _types(phone)[today] == ("cardio", "cardio")


def test_what_is_done_leaves_the_watch_and_stays_here(phone: TestClient, watch: DoneWatch) -> None:
    ask(phone, "save_run", kind="easy", name="Easy run")
    training(phone)
    assert len(watch.sent_runs) == 1  # it is still to be run
    ask(phone, "read_run")
    days = [{"day": w.TODAY.isoformat(), "sessions": []}]
    assert write(phone, "save_training_week", days=days).status_code == 200
    home = training(phone)
    assert watch.sent_runs == {}
    today = next(d for d in home["runs"]["days"] if d["day"] == w.TODAY.isoformat())
    assert len(today["done"]) == 1


def test_a_light_session_moves_no_progression(phone: TestClient) -> None:
    light = ask(phone, "propose", session_type="Full body", light=True).json()["exercises"]
    assert {(len(x["targets"]), x["kind"]) for x in light} == {(2, "override")}
    assert all(x["load"] == {} for x in light)
    marks = ask(phone, "propose", unavailable=["Rings"], sore=["knee_left"]).json()["exercises"]
    by_name = {x["exercise"]: x["marks"] for x in marks}
    assert by_name["Ring row"] == ["needs:Rings"]
    assert by_name["Split squat"] == ["loads:knee_left"]


def test_without_settings_there_are_no_runs(engine: sa.Engine, phone: TestClient) -> None:
    with engine.begin() as conn:
        conn.execute(sa.delete(t.heart_rate))
    assert training(phone)["runs"] is None
    assert ask(phone, "save_run", kind="easy", name="x").status_code == 404


def test_the_phones_own_calls(phone: TestClient, watch: DoneWatch) -> None:
    """The app is tested on these answers. UPDATE_CONTRACT=1 rewrites them after a change."""
    watch.recorded = [recorded(80, w.TODAY), recorded(5005, w.TODAY - timedelta(1), "run")]
    answers: dict[str, Any] = {}
    for request in json.loads((w.CONTRACT / "run_requests.json").read_text()):
        r = phone.post(f"/api/v1/training/{request['path']}", json=request["body"])
        assert r.status_code == 200, (request["path"], r.text)
        answers[request["path"]] = r.json()
    text = json.dumps(answers, indent=1, ensure_ascii=False) + "\n"
    path = w.CONTRACT / "run_responses.json"
    if os.environ.get("UPDATE_CONTRACT"):
        path.write_text(text)
    assert path.read_text() == text, "run_responses.json is stale"


# The past -----------------------------------------------------------------------------------------


def test_the_past_is_brought_once(engine: sa.Engine, tmp_path: Path) -> None:
    w.seed(engine)
    with engine.begin() as conn:
        for table in (t.run_log, t.heart_rate, t.week_pattern):
            conn.execute(sa.delete(table))
    runs = [
        {"activityId": 1, "startTimeLocal": "2030-03-01 19:00:00", "distance": 4000.0,
         "duration": 2100.0, "averageHR": 130.4, "maxHR": 144.0, "hrTimeInZone_3": 90.0},
        {"activityId": 2, "startTimeLocal": "2030-02-20 19:00:00", "distance": 7000.0,
         "duration": 2700.0, "averageHR": 160.0},
    ]  # fmt: skip
    answers: dict[str, Any] = {
        "zones": {"max_hr_setting": 200, "highest_recorded_run": 180, "zone2_top": 140},
        "runs": {"1": {"kind": "easy", "main_min": 30}, "2": {"kind": None}},
        "week": {"0": ["strength:Full body"], "1": ["easy"]},
    }
    (tmp_path / "runs.json").write_text(json.dumps(runs))
    (tmp_path / "answers.json").write_text(json.dumps(answers))
    found, said = history.read_files(tmp_path / "runs.json", tmp_path / "answers.json")
    today = date(2030, 3, 13)
    with engine.begin() as conn:
        assert len(history.apply(conn, found, said, today)) == 4
        assert history.apply(conn, found, said, today) == []
        rows = conn.execute(sa.select(t.run_log).order_by(t.run_log.c.day)).all()
    assert [(r.kind, r.main_s) for r in rows] == [(None, 2700), ("easy", 1800)]
    assert rows[1].under_share == pytest.approx(0.95)
    said.week[2] = ["strength:Nothing"]
    with engine.begin() as conn, pytest.raises(DomainError):
        history.apply(conn, found, said, today)
    del said.runs["2"]
    with engine.begin() as conn, pytest.raises(DomainError, match="without an answer"):
        history.apply(conn, found, said, today)
