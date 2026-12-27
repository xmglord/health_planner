"""A session changed for what hurts or is missing (R9.61), today's advice (R9.62) and the usual
week (R9.63), as the phone asks for them."""

from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import httpx2
import pytest
import sqlalchemy as sa
from starlette.testclient import TestClient

from health_planner.db import schema as t
from health_planner.domain.errors import DomainError
from health_planner.service.adapt import Adapt, AdaptAnswer, Adapter
from health_planner.service.model_calls import Meter
from tests import phone_world as w
from tests.fake_trainer import FixedTrainer, change
from tests.test_auth import FakeWorld
from tests.test_phone_api import AUTH, PHONE, REDIRECT, SNAPSHOT, serve, token


@pytest.fixture
def trainer() -> FixedTrainer:
    return FixedTrainer()


@pytest.fixture
def phone(engine: sa.Engine, trainer: FixedTrainer) -> Iterator[TestClient]:
    w.seed(engine)
    world = FakeWorld()
    with serve(engine, world, AUTH, trainer=trainer) as c:
        c.headers["authorization"] = f"Bearer {token(c, world, PHONE, REDIRECT)}"
        yield c


def ask(c: TestClient, call: str = "adapt", /, **body: Any) -> httpx2.Response:
    if call in ("adapt", "propose"):
        body = {"day": w.TODAY.isoformat(), "session_type": "Full body"} | body
    return c.post(f"/api/v1/training/{call}", json=body)


def swaps(r: httpx2.Response) -> list[tuple[str, str | None]]:
    assert r.status_code == 200, r.text
    return [(s["exercise"], s["replacement"]) for s in r.json()["swaps"]]


def test_what_it_names_is_accepted_by_the_user_and_computed_by_the_rules(
    engine: sa.Engine, phone: TestClient, trainer: FixedTrainer
) -> None:
    r = ask(phone, note="My elbow hurts when I pull", language="es")
    assert swaps(r) == [("Ring row", "Side bend"), ("Diamond push-up → Push-up", None)]
    prompt = trainer.prompts[0]
    assert "in Spanish" in prompt
    assert "Ring row: loads grip, elbow_left, elbow_right; uses Rings, Vest" in prompt
    assert "Diamond push-up → Push-up (drop set)" in prompt
    assert "Side bend" in prompt.split("<program>\n")[1]
    # Accepting is a change like any other.
    first, second = r.json()["swaps"]
    accepted = [
        {"exercise": first["tracks"][0], "action": "replace", "replacement": "Side bend",
         "reason": first["reason"]},
        *({"exercise": k, "action": "drop", "reason": second["reason"]} for k in second["tracks"]),
    ]  # fmt: skip
    lines = ask(phone, "propose", changes=accepted).json()["exercises"]
    assert [x["exercise"] for x in lines] == ["Side bend", "Split squat", "Plank"]
    assert lines[0]["targets"]
    with engine.connect() as conn:
        assert conn.execute(sa.select(t.model_call.c.purpose)).scalars().all() == ["training_adapt"]


def test_what_cannot_be_done_is_left_out(phone: TestClient, trainer: FixedTrainer) -> None:
    wrong = [
        change("Ring row", "Handstand"),  # not in the program
        change("Split squat", "Plank"),  # already in the session
        change("Deadlift", None),  # not in the session
        change("Diamond push-up", "Side bend"),  # a drop set is dropped whole
        change("Plank", "Side bend"),
        change("Plank", None),  # said twice
    ]
    trainer.answer = AdaptAnswer(changes=wrong, sore=[], see_someone=False)
    assert swaps(ask(phone, sore=["knee_left"])) == [("Plank", "Side bend")]


def test_a_replacement_does_not_load_what_hurts_nor_need_what_is_missing(
    phone: TestClient, trainer: FixedTrainer
) -> None:
    # The model says itself that the hands hurt, and names an exercise that loads them.
    row = [change("Split squat", "Feet-up row")]
    trainer.answer = AdaptAnswer(changes=row, sore=["grip"], see_someone=False)
    assert swaps(ask(phone, note="my hands hurt")) == []
    trainer.answer = AdaptAnswer(changes=row, sore=[], see_someone=False)
    assert swaps(ask(phone, unavailable=["Rings"])) == []
    assert swaps(ask(phone, sore=["knee_left"])) == [("Split squat", "Feet-up row")]


def test_what_should_not_be_trained_through(phone: TestClient, trainer: FixedTrainer) -> None:
    trainer.answer = AdaptAnswer(changes=[change("Plank", None)], sore=[], see_someone=True)
    assert ask(phone, note="my chest hurts").json() == {"swaps": [], "see_someone": True}


def test_when_it_is_not_asked(engine: sa.Engine, phone: TestClient, trainer: FixedTrainer) -> None:
    assert ask(phone).status_code == 422  # nothing hurts and nothing is missing
    assert trainer.prompts == []
    trainer.answer = None
    assert ask(phone, note="x").json()["code"] == "reader_unavailable"
    with engine.begin() as conn:
        c = t.model_call
        assert conn.execute(sa.select(sa.func.count()).select_from(c)).scalar_one() == 1  # paid
        conn.execute(sa.update(c).values(cost_usd=99))
    assert ask(phone, note="x").json()["code"] == "budget_reached"
    assert len(trainer.prompts) == 1


def test_what_replaces_an_exercise_of_a_light_session_is_light(phone: TestClient) -> None:
    swap = {"exercise": "Row", "action": "replace", "replacement": "Side bend", "reason": "x"}
    lines = ask(phone, "propose", light=True, changes=[swap]).json()["exercises"]
    assert lines[0]["exercise"] == "Side bend"
    assert {(len(x["targets"]), x["kind"]) for x in lines} == {(2, "override")}


def test_the_snapshot_says_what_to_do_today(engine: sa.Engine, phone: TestClient) -> None:
    advice = phone.get(SNAPSHOT).json()["training"]["advice"]
    assert [s["code"] for s in advice["well"]["sessions"]] == ["strength:Full body", "easy"]
    assert [r["why"] for r in advice["well"]["reasons"]] == ["in_week"]
    assert advice["ill"]["sessions"] == []
    assert [s["code"] for s in advice["ill"]["tomorrow"]] == ["easy"]
    # The session of a week ago was logged without its name, and is known by its exercises.
    with engine.begin() as conn:
        rest = {"day": w.TODAY, "sessions": [], "saved_at": w.NOW}
        conn.execute(sa.insert(t.week_day).values(**rest))
        conn.execute(sa.insert(t.week_day).values(rest | {"day": w.TODAY + timedelta(1)}))
    said = phone.get(SNAPSHOT).json()["training"]["advice"]["well"]
    assert said["sessions"][0]["code"] == "strength:Full body"
    assert said["reasons"][0]["why"] == "missed"


def test_without_runs_there_is_still_advice(engine: sa.Engine, phone: TestClient) -> None:
    with engine.begin() as conn:
        conn.execute(sa.delete(t.heart_rate))
    advice = phone.get(SNAPSHOT).json()["training"]["advice"]
    assert "easy" not in [s["code"] for s in advice["tired"]["sessions"]]


def test_the_usual_week_changes_the_days_nobody_changed(phone: TestClient) -> None:
    home = phone.get(SNAPSHOT).json()["training"]
    assert [s["code"] for s in home["usual"][1]] == ["easy"]
    saved = [{"day": (w.TODAY + timedelta(1)).isoformat(), "sessions": ["long"]}]
    kept = {"key": "key-week-1", "occurred_at": w.NOW.isoformat(), "days": saved}
    assert phone.post("/api/v1/save_training_week", json=kept).status_code == 200
    days = [["strength:Core"], [], [], [], ["easy"], [], []]
    r = ask(phone, "usual", days=days)
    assert [[s["code"] for s in d] for d in r.json()["usual"]] == days
    week = {d["day"]: d for d in phone.get(SNAPSHOT).json()["training"]["week"]}
    ahead = [week[(w.TODAY + timedelta(n)).isoformat()]["sessions"] for n in (1, 2)]
    assert [[s["code"] for s in d] for d in ahead] == [["long"], ["easy"]]


@pytest.mark.parametrize(
    "days",
    [[[]] * 7, [["strength:Nothing"], *[[]] * 6], [["easy", "easy"], *[[]] * 6], [["easy"]] * 6],
)
def test_a_usual_week_that_is_not_one(phone: TestClient, days: list[list[str]]) -> None:
    assert ask(phone, "usual", days=days).status_code == 422
    assert phone.get(SNAPSHOT).json()["training"]["usual"][1]


def test_without_a_model(engine: sa.Engine, phone: TestClient) -> None:
    meter = Meter(engine, 5, w.TZ, lambda: w.NOW)
    with pytest.raises(DomainError, match="no model"):
        Adapter(engine, None, meter).adapt(Adapt(day=w.TODAY, session_type="Full body", note="x"))
