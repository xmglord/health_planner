"""The weeks that passed, as the watch recorded them (requirement R9.60)."""

from collections.abc import Iterator
from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
import sqlalchemy as sa
from starlette.testclient import TestClient

from health_planner.db import schema as t
from health_planner.service import garmin_days
from health_planner.service.garmin import summary
from health_planner.service.training import type_by_exercises
from tests import phone_world as w
from tests.fake_watch import DoneWatch, recorded
from tests.test_auth import FakeWorld
from tests.test_phone_api import AUTH, PHONE, REDIRECT, serve, token

MONDAY = w.TODAY - timedelta(w.TODAY.weekday())
LAST_WEEK = w.TODAY - timedelta(7)  # a strength session was logged that day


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


def past(c: TestClient, day: date) -> dict[str, Any]:
    r = c.post("/api/v1/training/past", json={"day": day.isoformat()})
    assert r.status_code == 200, r.text
    return dict(r.json())


def on(week: dict[str, Any], day: date) -> dict[str, Any]:
    return dict(next(d for d in week["days"] if d["day"] == day.isoformat()))


def test_a_week_says_what_was_done_and_how_it_went(
    engine: sa.Engine, phone: TestClient, watch: DoneWatch
) -> None:
    with engine.begin() as conn:
        x = t.training_session
        conn.execute(
            sa.update(x).where(x.c.day == LAST_WEEK).values(source="garmin", garmin_activity_id=70)
        )
    # The session went past midnight, so the watch has it the day after.
    watch.recorded = [
        recorded(80, LAST_WEEK),
        recorded(81, LAST_WEEK, hour=18),
        recorded(70, LAST_WEEK + timedelta(1), "strength", 0),
        recorded(82, LAST_WEEK + timedelta(1), "strength"),
    ]
    week = past(phone, LAST_WEEK)
    assert week["complete"]
    assert len(week["days"]) == 7
    day = on(week, LAST_WEEK)
    assert day["sessions"][0]["figures"]["kcal"] == 210
    assert day["sessions"][0]["done"]["exercises"][0]["exercise"] == "Ring row"
    assert day["sessions"][0]["done"]["session_type"] == "Full body"  # by its exercises
    assert [x["activity_id"] for x in day["walks"]] == [80, 81]
    after = on(week, LAST_WEEK + timedelta(1))
    assert after["sessions"] == []
    assert [x["activity_id"] for x in after["others"]] == [82]  # recorded, and nobody read its sets
    empty = on(week, LAST_WEEK - timedelta(LAST_WEEK.weekday()))
    assert [empty[k] for k in ("sessions", "runs", "others", "walks")] == [[], [], [], []]
    assert week["first"] == (w.TODAY - timedelta(15)).isoformat()


def test_a_week_that_ended_is_asked_for_once(phone: TestClient, watch: DoneWatch) -> None:
    before = MONDAY - timedelta(14)
    for _ in range(2):
        past(phone, before)
        past(phone, w.TODAY)
    assert watch.asked == [before, MONDAY]  # this one, not again for ten minutes


@pytest.mark.parametrize(
    ("read", "later", "again"),
    [
        (0, timedelta(minutes=5), False),
        (0, timedelta(minutes=15), True),
        (7, timedelta(days=30), True),  # the day after it ended the watch may still be behind
        (8, timedelta(days=30), False),
    ],
)
def test_when_garmin_is_asked_again(
    engine: sa.Engine, read: int, later: timedelta, again: bool
) -> None:
    at = w.at(MONDAY + timedelta(read), 12)
    now = at + later
    with engine.begin() as conn:
        conn.execute(sa.insert(t.garmin_week).values(monday=MONDAY, read_at=at))
        assert garmin_days._wanted(conn, MONDAY, now, now.astimezone(w.TZ).date()) == again


def test_what_garmin_no_longer_has_leaves(engine: sa.Engine, watch: DoneWatch) -> None:
    w.seed(engine)
    watch.recorded = [recorded(80, w.TODAY), recorded(81, w.TODAY)]
    first = garmin_days.past_week(engine, watch, w.TODAY, w.TODAY, w.NOW)
    watch.recorded.pop()
    later = w.NOW + timedelta(hours=1)
    second = garmin_days.past_week(engine, watch, w.TODAY, w.TODAY, later)
    assert [len(x.days[-1].walks) for x in (first, second)] == [2, 1]
    assert second.days[-1].day == w.TODAY  # and none that has not come


def test_without_garmin_it_says_what_is_stored(phone: TestClient, watch: DoneWatch) -> None:
    watch.down = True
    week = past(phone, LAST_WEEK)
    assert not week["complete"]
    assert len(on(week, LAST_WEEK)["sessions"]) == 1
    watch.down = False
    assert past(phone, LAST_WEEK)["complete"]


def test_a_week_ahead_has_no_past(phone: TestClient) -> None:
    ahead = {"day": (w.TODAY + timedelta(7)).isoformat()}
    assert phone.post("/api/v1/training/past", json=ahead).status_code == 422


@pytest.mark.parametrize(
    ("sport", "kind"),
    [
        ("strength_training", "strength"),
        ("treadmill_running", "run"),
        ("walking", "walk"),
        ("cycling", "other"),
    ],
)
def test_the_sport_of_an_activity(sport: str, kind: str) -> None:
    got = summary(
        {"activityId": 1, "startTimeLocal": "2030-03-01 09:00:00", "averageHR": 118.4,
         "activityType": {"typeKey": sport}, "calories": 0.0}
    )  # fmt: skip
    assert (got.kind, got.avg_hr, got.kcal) == (kind, 118, None)


@pytest.mark.parametrize(
    ("done", "name"),
    [
        ({1, 2, 3}, "A"),
        ({1, 2, 9}, "A"),  # two of three, and half of A
        ({1, 8, 9}, None),
        ({3, 4}, None),  # both have the two
        ({1}, None),  # one of the four of A
        ({4, 5}, "B"),
        (set(), None),
    ],
)
def test_a_session_without_its_plan_is_named_by_its_exercises(
    done: set[int], name: str | None
) -> None:
    def tracks(*ids: int) -> list[Any]:
        return [SimpleNamespace(id=i) for i in ids]

    known = [("A", tracks(1, 2, 3, 4)), ("B", tracks(3, 4, 5))]
    assert type_by_exercises(known, done) == name
