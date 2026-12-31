"""Sessions to the watch and back, with a fake Garmin (requirements §8.4 and §8.5, ADR 0008)."""

import os
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import garminconnect
import pytest
import sqlalchemy as sa
from mcp import Client

from health_planner.config import Settings
from health_planner.db import schema as t
from health_planner.domain.errors import DomainError
from health_planner.domain.run_steps import Steps
from health_planner.domain.session_builder import Repeat, Rest, Step, Transition, Work
from health_planner.server import build_server
from health_planner.service.garmin import (
    Activity,
    GarminWatch,
    RunActivity,
    Summary,
    payload,
    seed_tokens,
)
from tests import training_world as w
from tests.test_get_day import SETTINGS
from tests.test_training import KEYS, anyio_backend, by_name, call, refused

__all__ = ["anyio_backend"]
pytestmark = pytest.mark.anyio
DAY = w.MONDAY.isoformat()


@dataclass
class FakeWatch:
    sent: dict[int, tuple[str, list[Step], date]] = field(default_factory=dict)
    deleted: list[int] = field(default_factory=list)
    done: list[Activity] = field(default_factory=list)
    down: bool = False

    def _answer(self) -> None:
        if self.down:
            raise DomainError("garmin_unavailable", "Garmin did not answer; try later")

    def send(self, name: str, steps: Sequence[Step], day: date) -> int:
        self._answer()
        workout_id = 700 + len(self.sent)
        self.sent[workout_id] = (name, list(steps), day)
        return workout_id

    def delete(self, workout_id: int) -> None:
        self._answer()
        self.deleted.append(workout_id)

    def strength(self, first: date, last: date) -> list[Activity]:
        self._answer()
        return self.done

    def send_run(self, name: str, steps: Steps, day: date, seconds: float | None) -> int:
        raise NotImplementedError

    def runs(self, first: date, last: date) -> list[RunActivity]:
        raise NotImplementedError

    def activities(self, first: date, last: date) -> list[Summary]:
        raise NotImplementedError


@pytest.fixture
def watch() -> FakeWatch:
    return FakeWatch()


@pytest.fixture
async def client(engine: sa.Engine, watch: FakeWatch) -> AsyncIterator[Client]:
    w.seed(engine)
    settings = Settings(SETTINGS.database_url, SETTINGS.time_zone, SETTINGS.day_cutoff,
                        training_tools=True)  # fmt: skip
    async with Client(build_server(settings, engine, now=lambda: w.NOW, watch=watch)) as c:
        yield c


async def plan(c: Client, **asked: Any) -> dict[str, Any]:
    p = await call(c, "propose_session", day=DAY, session_type="Full body", **asked)
    r = await call(c, "save_session", proposal_id=p["proposal_id"], day=DAY, key=next(KEYS))
    return dict(r)


Set = dict[str, Any]


def one(
    name: str, reps: int | None, kg: float = 0, seconds: float = 30, loaded: bool = False
) -> Set:
    category, plain, weighted = w.WATCH_NAMES[name]
    return {
        "setType": "ACTIVE",
        "exercises": [{"category": category, "name": weighted if loaded else plain}],
        "repetitionCount": reps,
        "weight": kg * 1000,
        "duration": seconds,
    }


def as_planned() -> list[Set]:
    """The first session of the program, set by set, as the watch would record it."""
    rest = {"setType": "REST", "duration": 60.0, "exercises": []}
    row = [one("Ring row", 8, 1, loaded=True) for _ in range(3)]
    squat = [one("Split squat", 10, 12) for _ in range(4)]
    drop = [one("Diamond push-up", 6), one("Push-up", 6)] * 2
    plank = [one("Plank", None, seconds=30.0) for _ in range(2)]
    return [y for x in row + squat + drop + plank for y in (x, rest)]


def activity(sets: list[Set], workout: int | None = 700, on: str = DAY, id_: int = 9) -> Activity:
    ids = (workout,) if workout else ()
    return Activity(id_, f"{on} 18:00:00", ids, {"exerciseSets": sets})


# To the watch -------------------------------------------------------------------------------------


async def test_a_saved_session_is_on_the_watch(client: Client, watch: FakeWatch) -> None:
    r = await plan(client)
    assert (r["on_watch"], r["watch_problem"]) == (True, None)
    ((name, steps, day),) = watch.sent.values()
    assert (name, day) == ("Full body", w.MONDAY)
    row, squat, drop, plank = steps
    assert row == Repeat(3, (Work("ROW", "WEIGHTED_INVERTED_ROW", 1.0,
                                  "Vest: shell; palms facing", "reps", 8.0), Rest()))  # fmt: skip
    assert isinstance(squat, Repeat)
    assert [s.description for s in squat.steps if isinstance(s, Work)] == [
        "left; Dumbbells: 6 kg", "right; Dumbbells: 6 kg",
    ]  # fmt: skip
    assert drop == Repeat(2, (  # its segments go one after another, with no rest between them
        Work("PUSH_UP", "DIAMOND_PUSH_UP", None, "segment 1", "reps", 6.0),
        Work("PUSH_UP", "PUSH_UP", None, "segment 2", "reps", 6.0),
        Rest(),
    ))  # fmt: skip
    assert plank == Repeat(
        2, (Transition(), Work("CORE", None, None, "Plank", "time", 30.0), Rest())
    )


async def test_a_new_plan_takes_the_old_one_off_the_watch(client: Client, watch: FakeWatch) -> None:
    await plan(client)
    r = await plan(client, changes=[{"exercise": "Plank", "action": "drop", "reason": "no time"}])
    assert r["on_watch"]
    assert (list(watch.sent), watch.deleted) == ([700, 701], [700])


async def test_without_garmin_the_plan_is_stored_and_can_be_sent_later(
    client: Client, watch: FakeWatch
) -> None:
    watch.down = True
    p = await call(client, "propose_session")
    save = {"proposal_id": p["proposal_id"], "day": DAY, "key": next(KEYS)}
    r = await call(client, "save_session", **save)
    assert (r["on_watch"], r["watch_problem"]) == (False, "Garmin did not answer; try later")
    assert len(r["training_day"]["planned"]) == 1
    watch.down = False
    assert (await call(client, "save_session", **save))["on_watch"]
    assert (await call(client, "save_session", **save))["on_watch"]
    assert len(watch.sent) == 1  # asked twice, sent once


# Back from it -------------------------------------------------------------------------------------


async def test_a_session_that_ran_its_plan_is_stored_with_its_rir(
    client: Client, watch: FakeWatch, engine: sa.Engine
) -> None:
    await plan(client)
    sets = as_planned()
    sets[0]["repetitionCount"] = 9
    sets[0]["weight"], sets[14]["weight"] = 1062.0, -1.0  # as the watch really writes them
    watch.done = [activity(sets)]
    rir = [{"exercise": "Ring row", "number": n, "rir": 2} for n in (1, 2, 3)]
    r = await call(client, "read_session", rir=[*rir, {"exercise": "Plank", "number": 7, "rir": 1}])
    (reading,) = r["readings"]
    got = by_name(reading["stored"]["exercises"])
    row = got["Ring row"]
    assert [(s["value"], s["target"], s["rir"]) for s in row["sets"]] == [
        (9, 8, 2), (8, 8, 2), (8, 8, 2),
    ]  # fmt: skip
    assert all(s["load"] == {"Vest": ["shell"]} for s in row["sets"])
    assert row["next"]["targets"] == [10, 9, 9]
    assert [(s["number"], s["side"]) for s in got["Split squat"]["sets"]] == [
        (1, "left"), (1, "right"), (2, "left"), (2, "right"),
    ]  # fmt: skip
    assert [s["value"] for s in got["Diamond push-up"]["sets"]] == [6, 6]
    assert got["Plank"]["next"]["targets"] == [35, 35]
    assert [n["number"] for n in reading["not_placed"]] == [7]
    day = await call(client, "get_training_day")
    assert (day["planned"][0]["status"], len(day["done"])) == ("done", 1)
    assert (await call(client, "read_session"))["readings"] == []  # never twice (T6)
    with engine.connect() as conn:
        assert set(conn.execute(sa.select(t.logged_set.c.origin)).scalars()) == {"watch_planned"}
        assert len(conn.execute(sa.select(t.garmin_snapshot)).all()) == 1


async def test_done_after_midnight_is_still_its_day(client: Client, watch: FakeWatch) -> None:
    await plan(client)
    watch.done = [activity(as_planned(), on="2027-03-02")]
    (reading,) = (await call(client, "read_session"))["readings"]
    assert reading["stored"]["day"] == DAY


async def test_the_next_days_own_session_waits_for_its_day(
    client: Client, watch: FakeWatch
) -> None:
    await plan(client)
    watch.done = [activity(as_planned(), workout=None, on="2027-03-02")]
    assert (await call(client, "read_session"))["readings"] == []


async def test_a_set_more_is_asked_about(client: Client, watch: FakeWatch) -> None:
    await plan(client)
    extra = one("Side bend", 12)
    watch.done = [activity([*as_planned(), extra])]
    (reading,) = (await call(client, "read_session"))["readings"]
    assert reading["stored"] is None
    asked = [s for s in reading["sets"] if s["questions"]]
    assert [(s["index"], s["exercise"], s["questions"]) for s in asked] == [
        (14, None, ["which_exercise"])
    ]
    confirm: dict[str, Any] = {"activity_id": 9, "day": DAY}
    assert await refused(client, "confirm_mapping", **confirm, key=next(KEYS)) == "invalid_argument"
    answer = {"index": 14, "exercise": "Ring row", "load": {"Vest": ["shell"]}, "value": 7}
    r = await call(client, "confirm_mapping", **confirm, key=next(KEYS), answers=[answer])
    row = by_name(r["session"]["exercises"])["Ring row"]
    assert [(s["number"], s["value"], s["target"]) for s in row["sets"]] == [
        (1, 8, 8), (2, 8, 8), (3, 8, 8), (4, 7, None),
    ]  # fmt: skip
    again = await refused(client, "confirm_mapping", **confirm, key=next(KEYS))
    assert again == "invalid_argument"


async def test_a_session_without_its_workout_always_asks(client: Client, watch: FakeWatch) -> None:
    """Equal counts do not show that the same exercises were done, and the watch guesses names."""
    await plan(client)
    watch.done = [activity(as_planned(), workout=None)]
    (reading,) = (await call(client, "read_session"))["readings"]
    assert (reading["ran_plan"], reading["stored"]) == (False, None)
    assert {s["watch_name"] for s in reading["sets"]} == {None}
    assert reading["sets"][0]["exercise"] == "Ring row"  # by its place in the plan
    accidental = {"index": 13, "discard": True}
    r = await call(
        client, "confirm_mapping", activity_id=9, day=DAY, key=next(KEYS), answers=[accidental]
    )
    assert len(by_name(r["session"]["exercises"])["Plank"]["sets"]) == 1


async def test_another_exercise_or_load_on_the_watch_is_asked(
    client: Client, watch: FakeWatch
) -> None:
    await plan(client)
    sets = as_planned()
    sets[0] = one("Side bend", 8, 1, loaded=True)  # swapped on the watch
    sets[2]["weight"] = 3000  # the shell and the small pair: only one way to weigh that
    sets[4]["weight"] = 77000  # nothing the user has weighs that
    sets[6]["repetitionCount"] = 0
    watch.done = [activity(sets)]
    (reading,) = (await call(client, "read_session"))["readings"]
    questions = {s["index"]: s["questions"] for s in reading["sets"] if s["questions"]}
    assert questions == {1: ["other_name"], 3: ["which_load"], 4: ["how_many"]}
    answers = [
        {"index": 1, "exercise": "Side bend", "load": {}},
        {"index": 3, "load": {"Vest": ["shell"]}},
        {"index": 4, "value": 9},
    ]
    r = await call(
        client, "confirm_mapping", activity_id=9, day=DAY, key=next(KEYS), answers=answers
    )
    got = by_name(r["session"]["exercises"])
    assert [s["load"] for s in got["Ring row"]["sets"]] == [
        {"Vest": ["shell", "small pair"]}, {"Vest": ["shell"]},
    ]  # fmt: skip
    assert got["Side bend"]["sets"][0]["value"] == 8
    assert got["Split squat"]["sets"][0]["value"] == 9


async def test_garmin_down_is_said_and_writes_nothing(client: Client, watch: FakeWatch) -> None:
    watch.down = True
    assert await refused(client, "read_session") == "garmin_unavailable"


# The client itself --------------------------------------------------------------------------------


async def test_the_workout_garmin_gets() -> None:
    steps: list[Step] = [
        Repeat(2, (Transition(), Work("CORE", None, None, "Plank", "time", 30.0), Rest())),
        Work("PLANK", "PLANK", 2.0, "", "lap", None),
    ]
    sent = payload("Core", steps).to_dict()
    repeat, skill = sent["workoutSegments"][0]["workoutSteps"]
    assert (repeat["stepOrder"], repeat["numberOfIterations"]) == (1, 2)
    inside = repeat["workoutSteps"]
    assert [s["stepOrder"] for s in inside] == [2, 3, 4]
    assert [s["endCondition"]["conditionTypeKey"] for s in inside] == ["time", "time", "lap.button"]
    assert (skill["stepOrder"], skill["endCondition"]["conditionTypeKey"]) == (5, "lap.button")
    assert skill["weightValue"] == 2.0


@pytest.mark.parametrize(
    ("error", "hours", "opens"),
    [
        (garminconnect.GarminConnectTooManyRequestsError, 47, False),
        (garminconnect.GarminConnectTooManyRequestsError, 49, True),
        (garminconnect.GarminConnectAuthenticationError, 49, False),
    ],
)
async def test_when_garmin_says_no_it_is_left_alone(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    error: type[Exception],
    hours: int,
    opens: bool,
) -> None:
    calls = []

    class Refusing:
        def __init__(self, **_: Any) -> None: ...
        def login(self, tokens: str) -> None:
            calls.append(tokens)
            raise error("no")

    monkeypatch.setattr(garminconnect, "Garmin", Refusing)
    tokens = tmp_path / "tokens.json"
    seed_tokens(str(tokens), "{}")
    assert tokens.stat().st_mode & 0o777 == 0o600
    clock = tokens.stat().st_mtime + 10
    watch = GarminWatch(str(tokens), clock=lambda: clock)

    def ask() -> None:
        with pytest.raises(DomainError) as refusal:
            watch.strength(w.MONDAY, w.MONDAY)
        assert refusal.value.code == "garmin_unavailable"

    ask()
    ask()
    assert len(calls) == 1  # the second did not reach Garmin
    clock += hours * 3600
    ask()
    assert len(calls) == (2 if opens else 1)
    os.utime(tokens, (clock + 60, clock + 60))  # seeded again
    ask()
    assert len(calls) == (3 if opens else 2)


@pytest.mark.parametrize("push_fails", [False, True])
async def test_a_workout_is_scheduled_and_pushed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, push_fails: bool
) -> None:
    calls: list[tuple[Any, ...]] = []

    class Garmin:
        def __init__(self, **_: Any) -> None: ...
        def login(self, tokens: str) -> None: ...
        def upload_strength_workout(self, workout: Any) -> dict[str, Any]:
            return {"workoutId": 71}

        def schedule_workout(self, workout_id: int, day: str) -> None:
            calls.append(("schedule", workout_id, day))

        def push_workout_to_device(self, workout_id: int) -> None:
            calls.append(("push", workout_id))
            if push_fails:
                raise garminconnect.GarminConnectTooManyRequestsError("no")

    monkeypatch.setattr(garminconnect, "Garmin", Garmin)
    tokens = tmp_path / "tokens.json"
    seed_tokens(str(tokens), "{}")
    steps = [Work("PLANK", None, None, "Plank", "time", 30.0)]
    assert GarminWatch(str(tokens)).send("Core", steps, w.MONDAY) == 71
    assert calls == [("schedule", 71, DAY), ("push", 71)]


async def test_a_server_without_a_login_says_so(tmp_path: Path) -> None:
    with pytest.raises(DomainError, match="seed its tokens"):
        GarminWatch(str(tmp_path / "none.json")).delete(1)
